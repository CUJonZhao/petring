#!/usr/bin/env python3
"""Replay recorded collar sessions to DeskPet as protocol v1 events.

  python3 scripts/replay_gateway.py a.bin b.bin              # real time
  python3 scripts/replay_gateway.py a.bin b.bin --speed 10
  python3 scripts/replay_gateway.py a.bin b.bin --dry-run    # only print the timeline

Connect the app to ws://127.0.0.1:8765/events. The clock starts with the first
connection, and the real gap between two recordings is kept, so the app falls
back to "unknown" there as it would with a live collar that went silent.

Amplitude can only tell moving from still, so the states are "active", "idle"
(still for a moment) and "rest" (still for --rest-after seconds). Each event
uses only samples recorded before it. The 50 mg boundary was calibrated on a
hand-carried walk, not on a dog, and CONFIDENCE is a fixed placeholder, not a
probability.
"""
import argparse
import asyncio
import importlib.util
import json
import time
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mock_gateway import HOST, PORT, accept_client, frame

ROOT = Path(__file__).resolve().parents[2]
CONFIDENCE = 0.75
VALID_S = 15.0       # protocol v1 freshness, in recording time
REST_AFTER_S = 30.0
CONFIRM = 2          # windows that must agree before moving/still flips

Moment = namedtuple("Moment", "at state mad")   # at: seconds since the first recording began


def load_gait():
    spec = importlib.util.spec_from_file_location("gait_analysis", ROOT / "experiments/gait_analysis.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Tracker:
    """Turns window amplitudes into states, looking only backwards."""

    def __init__(self, threshold, rest_after=REST_AFTER_S):
        self.threshold, self.rest_after = threshold, rest_after
        self.moving = None
        self.against = 0
        self.still_since = None

    def update(self, start, end, mad):
        moving = mad >= self.threshold
        if moving:
            candidate = None
        else:
            candidate = self.still_since if self.still_since is not None else start
        self.still_since = candidate
        if self.moving is None:
            self.moving = moving
        elif moving != self.moving:
            self.against += 1
            if self.against >= CONFIRM:
                self.moving, self.against = moving, 0
        else:
            self.against = 0
        if self.moving:
            return "active"
        if self.still_since is not None and end - self.still_since >= self.rest_after:
            return "rest"
        return "idle"


def session_moments(rows, length, last, threshold, rest_after):
    """Moments for one recording; windows with too few samples yield nothing."""
    moments, tracker, previous = [], Tracker(threshold, rest_after), None
    for row in rows:
        if "mad_mg" not in row:
            continue
        end = min(row["start_s"] + length, last)
        if previous is not None and end - previous > VALID_S:
            tracker = Tracker(threshold, rest_after)
        previous = end
        moments.append(Moment(end, tracker.update(row["start_s"], end, row["mad_mg"]), row["mad_mg"]))
    return moments


def build_timeline(paths, threshold=None, rest_after=REST_AFTER_S):
    """All recordings on one clock, in recorded order. Returns (moments, unix start or None)."""
    gait = load_gait()
    if threshold is None:
        threshold = gait.DEFAULT_THRESHOLDS["rest_max_mad_mg"]
    sessions = []
    for path in paths:
        times, accel, gyro, _, started = gait.load_samples(Path(path))
        rows = gait.windows(times, accel, gyro)
        sessions.append((started / 1000 if started else None, times[-1],
                         session_moments(rows, gait.WINDOW_S, times[-1], threshold, rest_after)))
    if len(sessions) > 1 and any(started is None for started, _, _ in sessions):
        raise SystemExit("Several recordings can only be joined when each has a start time (.bin with a clock)")
    sessions.sort(key=lambda item: item[0] or 0)
    origin, moments, busy_until = sessions[0][0], [], None
    for started, last, part in sessions:
        offset = started - origin if started is not None else 0.0
        if busy_until is not None and offset < busy_until:
            raise SystemExit("Recordings overlap; were they given twice?")
        busy_until = offset + last
        moments += [m._replace(at=m.at + offset) for m in part]
    if not moments:
        raise SystemExit("No usable windows in these recordings")
    return moments, origin


def segments(moments):
    """(start, end, state) runs; silence longer than VALID_S shows as unknown."""
    runs = []
    for index, moment in enumerate(moments):
        following = moments[index + 1].at if index + 1 < len(moments) else moment.at
        parts = [(moment.at, min(following, moment.at + VALID_S), moment.state)]
        if following > moment.at + VALID_S:
            parts.append((moment.at + VALID_S, following, "unknown"))
        for start, end, state in parts:
            if runs and runs[-1][2] == state:
                runs[-1] = (runs[-1][0], end, state)
            else:
                runs.append((start, end, state))
    return runs


def clock(origin, at):
    if origin is None:
        return f"{int(at // 60):02d}:{at % 60:04.1f}"
    return datetime.fromtimestamp(origin + at).strftime("%H:%M:%S")


def print_timeline(moments, origin):
    totals = {}
    for start, end, state in segments(moments):
        totals[state] = totals.get(state, 0) + end - start
        print(f"{clock(origin, start)}  {end - start:6.1f} s  {state}")
    print("Total: " + ", ".join(f"{state} {seconds:.0f} s" for state, seconds in totals.items()))


class Replay:
    def __init__(self, moments, origin, speed):
        self.moments, self.origin, self.speed = moments, origin, speed
        self.base = None        # monotonic time of recording second 0
        self.sequence = None
        self.finished = asyncio.Event()

    def due(self, index):
        return self.base + self.moments[index].at / self.speed

    def start(self):
        if self.base is not None:
            return
        # Skip the first window's fill time so the pet reacts at once.
        self.base = time.monotonic() - self.moments[0].at / self.speed
        self.sequence = int(time.time() * 1000)
        asyncio.get_running_loop().create_task(self.report())

    async def report(self):
        for start, _, state in segments(self.moments):
            await asyncio.sleep(max(0, self.base + start / self.speed - time.monotonic()))
            print(f"{clock(self.origin, start)}  {state}", flush=True)
        await asyncio.sleep(max(0, self.due(-1) + VALID_S / self.speed - time.monotonic()))
        self.finished.set()

    def event(self, index):
        now = datetime.now(timezone.utc)
        # Validity shrinks with speed, so a gap expires at the same recorded moment.
        valid = max(1.0, VALID_S / self.speed)
        return json.dumps({"device_id": "delta-replay",
                           "sequence": self.sequence + index,
                           "observed_at": now.isoformat(),
                           "expires_at": (now + timedelta(seconds=valid)).isoformat(),
                           "source": "replay",
                           "state": self.moments[index].state,
                           "confidence": CONFIDENCE}).encode()

    async def serve(self, reader, writer):
        try:
            if not await accept_client(reader, writer):
                return
            print("DeskPet connected", flush=True)
            self.start()
            late = time.monotonic() - 0.5
            for index in range(len(self.moments)):
                if self.due(index) < late:
                    continue    # went by while nobody was connected
                await asyncio.sleep(max(0, self.due(index) - time.monotonic()))
                writer.write(frame(self.event(index)))
                await writer.drain()
            await self.finished.wait()
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()


def speed_value(text):
    value = float(text)
    if not 1 <= value <= 20:
        raise argparse.ArgumentTypeError("must be between 1 and 20")
    return value


async def run(args, moments, origin):
    replay = Replay(moments, origin, args.speed)
    server = await asyncio.start_server(replay.serve, HOST, args.port)
    print(f"Replay gateway: ws://{HOST}:{args.port}/events, {moments[-1].at / args.speed:.0f} s at "
          f"{args.speed:g}x, waiting for DeskPet", flush=True)
    async with server:
        await replay.finished.wait()
    print("Replay finished", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sessions", nargs="+", type=Path, help="collar .bin files, or one exported .csv")
    parser.add_argument("--speed", type=speed_value, default=1.0, help="1 to 20 (default 1)")
    parser.add_argument("--threshold", type=float, help="moving/still boundary in mg (default: gait_analysis.py)")
    parser.add_argument("--rest-after", type=float, default=REST_AFTER_S,
                        help="seconds of stillness before the pet lies down (default 30)")
    parser.add_argument("--dry-run", action="store_true", help="print the timeline and exit")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    moments, origin = build_timeline(args.sessions, args.threshold, args.rest_after)
    if args.dry_run:
        print_timeline(moments, origin)
        return
    try:
        asyncio.run(run(args, moments, origin))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

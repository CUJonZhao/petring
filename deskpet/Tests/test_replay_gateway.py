#!/usr/bin/env python3
"""python3 Tests/test_replay_gateway.py — needs no recordings and no Mac."""
import asyncio
import base64
import csv
import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import replay_gateway as rg  # noqa: E402


def write_csv(path, parts):
    """parts: (seconds, shake in g, or None for a hole) at 20 Hz."""
    with open(path, "w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow("elapsed_ms ax_g ay_g az_g gx_dps gy_dps gz_dps".split())
        ms = 0
        for seconds, shake in parts:
            for i in range(int(seconds * 20)):
                if shake is not None:
                    writer.writerow([ms, 0, 0, 1 + (shake if i % 2 else -shake), 0, 0, 0])
                ms += 50


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def connect(port):
    for _ in range(100):
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            break
        except OSError:
            await asyncio.sleep(0.05)
    else:
        raise AssertionError("gateway did not start")
    key = base64.b64encode(os.urandom(16)).decode()
    writer.write(f"GET /events HTTP/1.1\r\nHost: x\r\nSec-WebSocket-Key: {key}\r\n\r\n".encode())
    head = await reader.readuntil(b"\r\n\r\n")
    assert b"101" in head.split(b"\r\n")[0]
    return reader, writer


async def read_event(reader):
    size = (await reader.readexactly(2))[1]
    if size == 126:
        size = struct.unpack(">H", await reader.readexactly(2))[0]
    return await reader.readexactly(size)


class TrackerTest(unittest.TestCase):
    def states(self, mads, rest_after=30):
        tracker = rg.Tracker(50, rest_after)
        return [tracker.update(2 * i, 2 * i + 4, mad) for i, mad in enumerate(mads)]

    def test_one_odd_window_does_not_flip(self):
        self.assertEqual(set(self.states([200, 200, 10, 200, 200])), {"active"})
        self.assertNotIn("active", self.states([1, 1, 300, 1, 1]))

    def test_still_then_rest(self):
        states = self.states([200, 200] + [1] * 20)
        self.assertEqual(states[2:4], ["active", "idle"])
        # Still from 4 s; rest once 30 s have passed.
        self.assertEqual(states.index("rest"), 15)

    def test_threshold_is_moving(self):
        self.assertEqual(self.states([50]), ["active"])
        self.assertEqual(self.states([49.9]), ["idle"])


class TimelineTest(unittest.TestCase):
    def test_hole_becomes_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.csv"
            write_csv(path, [(20, 0.2), (40, None), (20, 0.2)])
            moments, origin = rg.build_timeline([path])
        self.assertIsNone(origin)
        self.assertEqual([s for _, _, s in rg.segments(moments)], ["active", "unknown", "active"])

    def test_undated_recordings_are_not_joined(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ("a.csv", "b.csv")]
            for path in paths:
                write_csv(path, [(10, 0.2)])
            with self.assertRaises(SystemExit):
                rg.build_timeline(paths)


class GatewayTest(unittest.TestCase):
    def launch(self, *args):
        port = free_port()
        process = subprocess.Popen([sys.executable, *map(str, args), "--port", str(port)],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process, port

    def test_replay_stream_and_reconnect(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.csv"
            write_csv(path, [(30, 0.2), (60, 0.0)])
            process, port = self.launch(SCRIPTS / "replay_gateway.py", path, "--speed", 20)

            async def scenario():
                events = []
                reader, writer = await connect(port)
                for _ in range(5):
                    events.append(json.loads(await read_event(reader)))
                writer.close()
                await asyncio.sleep(0.6)
                reader, writer = await connect(port)
                while events[-1]["state"] != "rest":
                    events.append(json.loads(await asyncio.wait_for(read_event(reader), 5)))
                    expires = datetime.fromisoformat(events[-1]["expires_at"])
                    assert expires > datetime.now(timezone.utc)
                writer.close()
                return events

            events = asyncio.run(scenario())
            self.assertEqual(process.wait(timeout=15), 0)
        numbers = [e["sequence"] for e in events]
        self.assertEqual(numbers, sorted(set(numbers)))
        self.assertGreater(max(b - a for a, b in zip(numbers, numbers[1:])), 1)  # time moved on while away
        self.assertEqual({e["source"] for e in events}, {"replay"})
        self.assertEqual(list(dict.fromkeys(e["state"] for e in events)), ["active", "idle", "rest"])

    def test_mock_faults(self):
        _, port = self.launch(SCRIPTS / "mock_gateway.py", "--faults", "--interval", 0.1)

        async def scenario():
            reader, writer = await connect(port)
            messages = [await asyncio.wait_for(read_event(reader), 5) for _ in range(8)]
            writer.close()
            return messages

        messages = asyncio.run(scenario())
        good = [json.loads(m) for m in messages[::2]]
        self.assertEqual({e["source"] for e in good}, {"simulator"})
        bad, broken = [], 0
        for message in messages[1::2]:
            try:
                bad.append(json.loads(message))
            except ValueError:
                broken += 1
        self.assertEqual(broken, 1)
        self.assertEqual({e["source"] for e in bad}, {"fault"})
        now = datetime.now(timezone.utc)
        self.assertEqual(sum(datetime.fromisoformat(e["expires_at"]) < now for e in bad), 1)
        self.assertEqual(sum(e["confidence"] < 0.6 for e in bad), 1)
        pairs = [(json.loads(a), b) for a, b in zip(messages[::2], messages[1::2])]
        repeats = [a for a, b in pairs if b.endswith(b"}") and json.loads(b)["sequence"] == a["sequence"]]
        self.assertEqual(len(repeats), 1)


if __name__ == "__main__":
    unittest.main()

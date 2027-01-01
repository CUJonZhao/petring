#!/usr/bin/env python3
"""Small localhost WebSocket event source for DeskPet UI testing."""

import asyncio
import argparse
import base64
import hashlib
import json
from datetime import datetime, timedelta, timezone

HOST = "127.0.0.1"
PORT = 8765
STATES = ("idle", "active", "walk", "drink", "rest", "bark")
FAULTS = ("malformed", "stale", "replayed", "unsure")
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def frame(payload: bytes) -> bytes:
    size = len(payload)
    if size < 126:
        return bytes([0x81, size]) + payload
    return bytes([0x81, 126]) + size.to_bytes(2, "big") + payload


async def accept_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> bool:
    """Answer the WebSocket handshake on /events; False means the request was refused."""
    request = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
    lines = request.decode("latin1").split("\r\n")
    if not lines[0].startswith("GET /events "):
        writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
        await writer.drain()
        return False
    headers = {name.strip().lower(): value.strip()
               for name, _, value in (line.partition(":") for line in lines[1:] if ":" in line)}
    key = headers.get("sec-websocket-key")
    if not key:
        writer.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
        await writer.drain()
        return False
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    writer.write(("HTTP/1.1 101 Switching Protocols\r\n"
                  "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                  f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
    await writer.drain()
    return True


def fault(kind: str, sequence: int) -> bytes:
    """A message the app must ignore. Its source is "fault" so a leak is easy to spot."""
    if kind == "malformed":
        return b'{"device_id":"delta-mock","state":'
    now = datetime.now(timezone.utc)
    observed = now - timedelta(seconds=60 if kind == "stale" else 0)
    return json.dumps({"device_id": "delta-mock",
                       "sequence": sequence - 1 if kind == "replayed" else sequence,
                       "observed_at": observed.isoformat(),
                       "expires_at": (observed + timedelta(seconds=15)).isoformat(),
                       "source": "fault",
                       "state": "bark",
                       "confidence": 0.3 if kind == "unsure" else 0.99}).encode()


def event(sequence: int) -> bytes:
    now = datetime.now(timezone.utc)
    return json.dumps({"device_id": "delta-mock",
                       "sequence": sequence,
                       "observed_at": now.isoformat(),
                       "expires_at": (now + timedelta(seconds=15)).isoformat(),
                       "source": "simulator",
                       "state": STATES[sequence % len(STATES)],
                       "confidence": 0.99}).encode()


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter,
                 args: argparse.Namespace, counter: list[int]) -> None:
    try:
        if not await accept_client(reader, writer):
            return
        print("DeskPet connected")
        sent = 0
        while True:
            writer.write(frame(event(counter[0])))
            await writer.drain()
            counter[0] += 1
            sent += 1
            if args.drop_after and sent >= args.drop_after:
                print("Mock gateway dropped connection")
                return
            if args.pause_after and sent >= args.pause_after:
                print("Mock gateway paused events")
                await asyncio.sleep(3600)
            if args.faults:
                await asyncio.sleep(args.interval / 2)
                writer.write(frame(fault(FAULTS[sent % len(FAULTS)], counter[0])))
                await writer.drain()
                await asyncio.sleep(args.interval / 2)
            else:
                await asyncio.sleep(args.interval)
    except (asyncio.IncompleteReadError, ConnectionError, TimeoutError, asyncio.CancelledError):
        pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drop-after", type=int, default=0,
                        help="close each connection after N events to test reconnect")
    parser.add_argument("--pause-after", type=int, default=0,
                        help="stop sending after N events to test the watchdog")
    parser.add_argument("--faults", action="store_true",
                        help="slip a malformed, stale, replayed or low-confidence event after each good one")
    parser.add_argument("--interval", type=float, default=4,
                        help="seconds between good events (default 4)")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    counter = [int(datetime.now(timezone.utc).timestamp() * 1000)]
    server = await asyncio.start_server(
        lambda reader, writer: handle(reader, writer, args, counter), HOST, args.port)
    print(f"Mock gateway: ws://{HOST}:{args.port}/events")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass

#!/usr/bin/env python3
"""Expose one fixed organizer socket on the isolated container's loopback."""
import asyncio

SOCKET = "/run/pcb-gateway/gateway.sock"


async def copy(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()


async def bridge(reader, writer):
    try:
        upstream, out = await asyncio.open_unix_connection(SOCKET)
        await asyncio.gather(copy(reader, out), copy(upstream, writer))
    finally:
        writer.close()


async def main():
    server = await asyncio.start_server(bridge, "127.0.0.1", 18432)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())

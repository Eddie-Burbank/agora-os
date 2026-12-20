#!/usr/bin/env python3
import asyncio
import json
import sys
import iroh

ALPN = b"agora/1"


async def main():
    ticket_str = sys.argv[1].strip()
    path = sys.argv[2] if len(sys.argv) > 2 else "index.html"

    builder = iroh.EndpointBuilder()
    builder = builder.apply_n0() or builder
    endpoint = await builder.bind()
    await endpoint.online()

    ticket = iroh.EndpointTicket.from_string(ticket_str)
    conn = await endpoint.connect(ticket.endpoint_addr(), ALPN)
    stream = await conn.open_bi()

    await stream.send().write_all(json.dumps({"cmd": "get", "path": path}).encode("utf-8"))
    await stream.send().finish()

    raw = await stream.recv().read_to_end(10 * 1024 * 1024)
    print(json.dumps(json.loads(raw.decode("utf-8")), indent=2))
    await endpoint.close()


if __name__ == "__main__":
    asyncio.run(main())
    
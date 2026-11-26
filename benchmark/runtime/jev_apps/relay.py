import asyncio
import os
import sys
from functools import partial

APPS = (("kanban.test", 1337), ("odoo.test", 8069), ("glpi.test", 80))


async def bridge(connect, reader, writer):
    peer = None
    async def copy(source, target):
        while block := await source.read(65536):
            target.write(block)
            await target.drain()
        if target.can_write_eof():
            target.write_eof()
    try:
        upstream, peer = await connect()
        await asyncio.gather(copy(reader, peer), copy(upstream, writer))
    except OSError:
        pass
    finally:
        writer.close()
        if peer:
            peer.close()


async def main():
    os.umask(0o077)
    services = []
    for host, port in APPS:
        path = "/run/jev-apps/" + host + ".sock"
        if sys.argv[1] == "apps":
            service = await asyncio.start_unix_server(partial(bridge, partial(asyncio.open_connection, host, port)), path)
        elif sys.argv[1] == "desktop":
            service = await asyncio.start_server(partial(bridge, partial(asyncio.open_unix_connection, path)), "127.0.0.1", port)
        else:
            raise ValueError("Unknown role")
        services.append(service)
    await asyncio.gather(*(s.serve_forever() for s in services))


if __name__ == "__main__":
    asyncio.run(main())

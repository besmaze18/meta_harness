import asyncio
import logging
import signal

from .service import Settings, serve


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await serve(Settings.from_env(), stop)


if __name__ == "__main__":
    asyncio.run(main())

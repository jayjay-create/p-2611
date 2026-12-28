"""The one process: it serves the page and, in a loop beside it, runs the household.

    python3 -m haushalt.daemon [--port N] [--data DIR] [--icloud DIR] [--fake-bridge FILE]

Without options it works on the real data. `--fake-bridge` keeps the reminders in FILE
instead of Apple Reminders, for trying things out.
"""

import argparse
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from haushalt.bridge import Bridge, FakeBridge
from haushalt.bridge_eventkit import EventKitBridge
from haushalt.household import Household, SystemClock
from haushalt.ownlist import OwnList
from haushalt.store import Backup, Store, secret
from haushalt.web import Server

PORT = 8747
INTERVAL_SECONDS = 300.0
# The wait is cut into slices and judged by the wall clock, which goes on while the Mac
# sleeps, so that a run follows soon after it wakes.
SLICE_SECONDS = 10.0


def data_dir(home: Path) -> Path:
    return home / "Library" / "Application Support" / "haushalt"


def icloud_dir(home: Path) -> Path:
    return home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"


def loop(
    run: Callable[[], None],
    wake: threading.Event,
    stop: threading.Event,
    interval: float = INTERVAL_SECONDS,
    slice_seconds: float = SLICE_SECONDS,
    now: Callable[[], float] = time.time,
) -> None:
    while not stop.is_set():
        wake.clear()  # before the run: a write during it asks for the next one
        run()
        until = now() + interval
        while now() < until and not stop.is_set():
            if wake.wait(min(slice_seconds, max(until - now(), 0))):
                break


def main(argv: list[str] | None = None) -> None:
    home = Path.home()
    parser = argparse.ArgumentParser(description="Haushalt")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--data", type=Path, default=data_dir(home))
    parser.add_argument("--icloud", type=Path, default=icloud_dir(home))
    parser.add_argument("--fake-bridge", type=Path)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    bridge: Bridge = (
        FakeBridge(args.fake_bridge)
        if args.fake_bridge
        else EventKitBridge(args.data / "reminders-helper")
    )
    household = Household(
        Store(args.data / "data.json"),
        OwnList(bridge),
        Backup(args.icloud, args.data),
        SystemClock(),
    )
    wake = threading.Event()
    token = secret(args.data / "token")
    server = Server(household, args.port, wake.set, token)  # fails here if the port is taken
    threading.Thread(
        target=loop, args=(household.run, wake, threading.Event()), daemon=True
    ).start()
    # The secret stays out of the log: the link adds it after "#".
    logging.getLogger("haushalt").info("page at %s/#<%s>", server.origin, args.data / "token")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()

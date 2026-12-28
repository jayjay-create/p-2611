"""The real server over a world with a file-backed stand-in, on a free port."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from world import World

from haushalt.bridge import FakeBridge
from haushalt.store import secret
from haushalt.web import Server


@contextmanager
def serving(root: Path) -> Iterator[tuple[World, Server]]:
    world = World(root, fake=FakeBridge(root / "reminders.json"))
    token = secret(world.data.parent / "token")
    server = Server(world.home, 0, lambda: None, token)  # the tests run the household
    thread = threading.Thread(target=server.serve_forever, args=(0.02,))
    thread.start()
    try:
        yield world, server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

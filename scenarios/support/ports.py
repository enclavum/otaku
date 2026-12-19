"""A port for otaku's own server to serve a scenario at: one nothing else in
the suite can be handed, however many xdist workers run at once.

A port is asked for in config.toml (or `OTAKU_WEB_PORT`), so it has to be
named before anything binds it: asking the OS for a free one and letting
it go leaves a window for another worker to be handed the same port. These
come from below every OS's ephemeral range (Linux's starts at 32768, macOS's
and Windows' at 49152), where the OS never hands out a port of its own
choosing — a scripted server's, a client socket's — and each worker takes
ports from a block of its own, so no two workers ever name the same one."""

import itertools
import os
import socket
from collections.abc import Iterator

_FIRST = 20000
# Ports a worker owns, and how many workers' blocks fit below 30000.
_BLOCK = 500
_BLOCKS = 20


def _ports() -> Iterator[int]:
    worker = os.environ.get("PYTEST_XDIST_WORKER", "gw0")  # "gw0", "gw1", …; unset when serial
    start = _FIRST + int(worker.removeprefix("gw") or 0) % _BLOCKS * _BLOCK
    return itertools.cycle(range(start, start + _BLOCK))


_NEXT = _ports()


def unused_port() -> int:
    """The worker's next port that nothing on this machine is listening on:
    one taken outside the suite is passed over."""
    for _ in range(_BLOCK):
        port = next(_NEXT)
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                continue
        return port
    raise RuntimeError("every port of this worker's block is taken")

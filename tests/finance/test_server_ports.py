"""Servers for tests keep off the ports that others are given."""

import random
import socket

import pytest
from postgres import server_port


def test_no_other_process_can_be_given_the_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = []
    for process in range(4):
        monkeypatch.setenv("PYTEST_XDIST_WORKER", f"gw{process}")
        found.append({server_port() for _ in range(50)})
    # Linux gives out ports from here on, to containers and to anyone who asks for one.
    assert max(set.union(*found)) < 32_768
    assert len(set.union(*found)) == sum(map(len, found))


def test_a_port_in_use_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    free = server_port()
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        ports = [taken.getsockname()[1], free]
        monkeypatch.setattr(random, "sample", lambda *_: ports)
        assert server_port() == free

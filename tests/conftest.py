"""Shared pytest configuration: live-test gating and non-loopback network guard."""
import os
import socket

import pytest

_ORIG_CREATE_CONNECTION = socket.create_connection


def _guard_non_loopback(address, *args, **kwargs):
    host = address[0] if isinstance(address, tuple) and address else str(address)
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise RuntimeError(f"Non-loopback network connection blocked in tests: {address!r}")
    return _ORIG_CREATE_CONNECTION(address, *args, **kwargs)


def pytest_configure(config):
    if os.getenv("RR_LIVE") != "1":
        socket.create_connection = _guard_non_loopback


def pytest_collection_modifyitems(config, items):
    if os.getenv("RR_LIVE") == "1":
        return
    skip_live = pytest.mark.skip(reason="live tests skipped unless RR_LIVE=1")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)

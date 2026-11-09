"""Fail closed on application network I/O outside the running fake servers."""
import asyncio
import socket

import pytest
from tests.proxy_simule import PORTS_SIMULES


@pytest.fixture(autouse=True)
def reseau_simule_uniquement(monkeypatch):
    original = asyncio.BaseEventLoop.create_connection

    async def controle(loop, protocol_factory, host=None, port=None, **kwargs):
        if host != "127.0.0.1" or port not in PORTS_SIMULES or kwargs.get("sock") is not None:
            raise AssertionError("Connexion hors simulateur interdite")
        return await original(loop, protocol_factory, host, port, **kwargs)

    def dns_interdit(*args, **kwargs):
        raise AssertionError("Resolution DNS interdite pendant les tests")

    monkeypatch.setattr(asyncio.BaseEventLoop, "create_connection", controle)
    monkeypatch.setattr(socket, "getaddrinfo", dns_interdit)

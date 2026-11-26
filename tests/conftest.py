"""Shared test configuration: network access is blocked unless a test is marked ``network``."""

import socket

import pytest


@pytest.fixture(autouse=True)
def _block_network(request, monkeypatch):
  if request.node.get_closest_marker("network"):
    return

  def guarded(*_args, **_kwargs):
    raise OSError("Network access is disabled in unit tests (mark the test with @network)")

  monkeypatch.setattr(socket.socket, "connect", guarded)
  monkeypatch.setattr(socket.socket, "connect_ex", guarded)
  monkeypatch.setattr(socket, "create_connection", guarded)
  monkeypatch.setattr(socket, "getaddrinfo", guarded)

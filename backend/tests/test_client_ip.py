from starlette.requests import Request

from fanfaron.config import settings
from fanfaron.routers.dependencies import client_ip


def _request(client_host: str | None, headers: dict[str, str] | None = None) -> Request:
    scope: dict = {
        "type": "http",
        "headers": [(k.encode(), v.encode()) for k, v in (headers or {}).items()],
    }
    if client_host is not None:
        scope["client"] = (client_host, 12345)

    return Request(scope)


def test_directclient_ip():
    """Without a proxy, the client IP is the peer address."""
    assert client_ip(_request("1.2.3.4")) == "1.2.3.4"


def test_missing_client_is_unknown():
    """A request with no peer address reports the client IP as unknown."""
    assert client_ip(_request(None)) == "unknown"


def test_trusted_proxy_uses_x_real_ip(monkeypatch):
    """Behind a trusted proxy, the client IP comes from X-Real-IP."""
    monkeypatch.setattr(settings, "trusted_proxies", ["10.0.0.1"])
    request = _request("10.0.0.1", {"x-real-ip": "5.6.7.8"})
    assert client_ip(request) == "5.6.7.8"


def test_trusted_proxy_without_header_falls_back(monkeypatch):
    """With no X-Real-IP from a trusted proxy, the client IP is the peer address."""
    monkeypatch.setattr(settings, "trusted_proxies", ["10.0.0.1"])
    assert client_ip(_request("10.0.0.1")) == "10.0.0.1"


def test_untrusted_peer_ignores_x_real_ip(monkeypatch):
    """An untrusted peer cannot set its client IP with X-Real-IP."""
    monkeypatch.setattr(settings, "trusted_proxies", ["10.0.0.1"])
    request = _request("9.9.9.9", {"x-real-ip": "5.6.7.8"})
    assert client_ip(request) == "9.9.9.9"


def test_trusted_proxy_cidr_uses_x_real_ip(monkeypatch):
    """A peer inside a trusted CIDR range counts as a trusted proxy."""
    monkeypatch.setattr(settings, "trusted_proxies", ["10.89.0.0/24"])
    request = _request("10.89.0.48", {"x-real-ip": "5.6.7.8"})
    assert client_ip(request) == "5.6.7.8"


def test_peer_outside_trusted_cidr_ignores_x_real_ip(monkeypatch):
    """A peer outside the trusted CIDR range cannot set its client IP with X-Real-IP."""
    monkeypatch.setattr(settings, "trusted_proxies", ["10.89.0.0/24"])
    request = _request("192.168.1.1", {"x-real-ip": "5.6.7.8"})
    assert client_ip(request) == "192.168.1.1"


def test_malformed_trusted_entry_is_skipped(monkeypatch):
    """A malformed trusted proxy entry is skipped, and the valid ones still apply."""
    monkeypatch.setattr(settings, "trusted_proxies", ["not-an-ip", "10.0.0.1"])
    request = _request("10.0.0.1", {"x-real-ip": "5.6.7.8"})
    assert client_ip(request) == "5.6.7.8"

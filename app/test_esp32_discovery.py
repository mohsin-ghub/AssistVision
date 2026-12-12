import hmac
import logging
import shutil
import socket
import subprocess
from ipaddress import IPv4Address
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import esp32_discovery as discovery
from app import create_app


KEY = bytes(range(32)).hex().encode("ascii")  # Public test fixture.
NONCE = bytes(range(16))


def signed_request(ip, nonce=NONCE, key=KEY):
    body = discovery.REQUEST + nonce + IPv4Address(ip).packed
    return body + hmac.digest(key, body, "sha256")


def udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_request_requires_exact_packet_authenticated_nonce_and_sender():
    ip = IPv4Address("192.168.10.12")
    valid = signed_request(ip)
    assert discovery.authenticate(valid, ip, KEY) == NONCE
    assert discovery.authenticate(valid, IPv4Address("192.168.10.13"), KEY) is None
    for malformed in (b"", valid[:-1], valid + b"x", b"AVR1" + valid[4:], valid[:4] + b"x" + valid[5:],
                      signed_request(ip, key=b"wrong test key")):
        assert discovery.authenticate(malformed, ip, KEY) is None


@pytest.mark.parametrize("second", ["10.23.0.4", "192.168.4.1"])
def test_capture_discovery_status_tracks_only_accepted_probes_and_resets(tmp_path, monkeypatch, second):
    def new_app():
        return create_app(tmp_path / "test.db", meals_root=tmp_path / "meals", start_esp32_worker=False)

    app = new_app()
    client = app.test_client()
    camera = app.extensions["esp32_camera"]
    responder = discovery.DiscoveryResponder("0.0.0.0", 5000, KEY.decode(), app.logger, camera=camera)
    clock = SimpleNamespace(now=100)
    monkeypatch.setattr(discovery, "time", SimpleNamespace(monotonic=lambda: clock.now))
    first = "192.168.10.12"
    nonce2, nonce3 = b"y" * 16, b"z" * 16
    replies = []

    def reply(target, _, port, nonce, key):
        if target[1] == 0:
            return False
        if target[1] == 1:
            raise OSError("route disappeared")
        replies.append(target[0])
        return True

    monkeypatch.setattr(discovery, "reply_to_peer", reply)

    def check(ip):
        response = client.get("/capture/esp32/discovery")
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json == {"fresh": ip is not None, "ip": ip}

    def datagrams():
        check(None)
        yield b"malformed", (first, 1234)
        yield signed_request(first, key=b"wrong test key"), (first, 1234)
        yield signed_request(first), (second, 1234)
        yield signed_request(first), (first, 0)
        yield signed_request(first), (first, 1)
        check(None)
        yield signed_request(first), (first, 1234)
        check(first)
        clock.now = 140
        yield signed_request(first), (first, 1234)  # Retained beyond the former 30-second nonce window.
        check(first)
        clock.now = 190
        check(None)  # The duplicate did not extend the freshness of the address.
        yield signed_request(first, nonce2), (first, 1234)
        check(first)
        clock.now = 200
        yield signed_request(second, nonce3), (second, 1234)
        check(second)
        clock.now = 250
        yield signed_request(second, nonce3), (second, 1234)
        check(second)
        assert new_app().test_client().get("/capture/esp32/discovery").json == {"fresh": False, "ip": None}
        clock.now = 280
        yield signed_request(second, b"w" * 16), (second, 1234)
        clock.now = 369
        check(second)
        clock.now = 370
        check(None)

    class Listener:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def recvfrom(self, size):
            try:
                return next(packets)
            except StopIteration:
                responder._stop.set()
                raise socket.timeout from None

    packets = datagrams()
    responder._serve(Listener(), IPv4Address("0.0.0.0"), KEY)
    assert replies == [first, first, second, second]
    assert client.post("/capture/esp32/discovery").status_code == 405


@pytest.mark.parametrize("address", ["192.168.10.12", "192.168.4.1"])
def test_automatic_preview_requires_the_current_address_but_manual_preview_does_not(tmp_path, address):
    app = create_app(tmp_path / "test.db", meals_root=tmp_path / "meals", start_esp32_worker=False)
    client = app.test_client()
    path = "/capture/esp32/stream"
    camera = app.extensions["esp32_camera"]
    with patch("app.HTTPConnection") as connect:
        connect.return_value.request.side_effect = OSError
        assert client.post(path, json={"ip": address, "automatic": True}).status_code == 409
        camera.record(IPv4Address("192.168.10.13"))
        assert client.post(path, json={"ip": address, "automatic": True}).status_code == 409
        connect.assert_not_called()
        assert client.post(path, json={"ip": "192.168.4.1", "automatic": False}).status_code == 502
        connect.assert_called_once_with("192.168.4.1", 81, timeout=5)
        connect.reset_mock()
        camera.record(IPv4Address(address))
        assert client.post(path, json={"ip": address, "automatic": True}).status_code == 502
        connect.assert_called_once_with(address, 81, timeout=5)


def test_capture_page_address_selection_and_preview_pinning(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to run the Capture page script fixtures")
    app = create_app(tmp_path / "test.db", meals_root=tmp_path / "meals", start_esp32_worker=False)
    page = app.test_client().get("/capture")
    assert page.status_code == 200
    script = Path(__file__).with_name("test_capture_esp32_ui.cjs")
    result = subprocess.run([node, str(script)], input=page.data, capture_output=True, timeout=20)
    assert result.returncode == 0, (result.stdout + result.stderr).decode("utf-8", errors="replace")


def test_udp_response_port_replay_unavailable_server_and_lifecycle(monkeypatch):
    monkeypatch.setattr(discovery, "private", lambda ip: ip.is_loopback)
    port = udp_port()
    service = discovery.DiscoveryResponder("0.0.0.0", 5081, KEY.decode(), logging.getLogger(__name__), udp_port=port)
    with service, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        thread = service._thread
        assert thread is not None and service.start() and service._thread is thread
        target = ("127.0.0.1", port)
        client.settimeout(0.2)
        client.sendto(b"x" * 1024, target)
        client.sendto(signed_request(target[0], key=b"wrong test key"), target)
        with pytest.raises(socket.timeout):
            client.recvfrom(128)
        client.settimeout(2)
        valid = signed_request(target[0])
        client.sendto(valid, target)
        reply, sender = client.recvfrom(128)
        assert sender[0] == target[0]
        body = b"AVR1" + NONCE + IPv4Address(sender[0]).packed + (5081).to_bytes(2, "big")
        assert reply == body + hmac.digest(KEY, body, "sha256")
        client.settimeout(0.2)
        client.sendto(valid, target)
        with pytest.raises(socket.timeout):
            client.recvfrom(128)
    assert not thread.is_alive()
    service.close()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.settimeout(0.2)
        client.sendto(signed_request("127.0.0.1"), ("127.0.0.1", port))
        with pytest.raises((socket.timeout, ConnectionResetError)):
            client.recvfrom(128)
    with service:
        assert service._thread is not None and service._thread is not thread


def test_occupied_discovery_port_is_reported_and_can_be_retried(caplog):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
        other.bind(("0.0.0.0", 0))
        port = other.getsockname()[1]
        service = discovery.DiscoveryResponder("0.0.0.0", 5000, KEY.decode(), logging.getLogger(__name__), udp_port=port)
        assert not service.start()
        assert f"could not start on UDP {port}" in caplog.text
        assert "HTTP service remains available" in caplog.text
    with service:
        assert service._thread is not None


@pytest.mark.parametrize("host,port,token", [
    ("0.0.0.0", 5000, ""), ("0.0.0.0", 5000, "short"), ("0.0.0.0", 5000, "!" * 64),
    ("0.0.0.0", 0, KEY.decode()), ("127.0.0.1", 5000, KEY.decode()),
    ("::", 5000, KEY.decode()), ("8.8.8.8", 5000, KEY.decode()),
])
def test_invalid_discovery_configuration_does_not_bind(host, port, token, monkeypatch):
    def unexpected_socket(*_):
        pytest.fail("Disabled discovery attempted to bind a socket")

    monkeypatch.setattr(discovery.socket, "socket", unexpected_socket)
    responder = discovery.DiscoveryResponder(host, port, token, logging.getLogger(__name__))
    assert not responder.start()
    responder.close()


def test_response_uses_route_source_and_respects_explicit_http_interface(monkeypatch):
    routes = {"192.168.10.12": "192.168.10.5", "10.2.0.3": "10.2.0.2", "192.168.4.1": "192.168.4.37",
              "172.17.0.12": "127.0.0.1"}
    sent = []

    class RouteSocket:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def settimeout(self, seconds):
            assert seconds <= 0.25

        def connect(self, target):
            self.target = target

        def getsockname(self):
            return routes[self.target[0]], 49152

        def send(self, packet):
            sent.append((self.target, packet))

    monkeypatch.setattr(discovery.socket, "socket", lambda *_: RouteSocket())
    for peer in ("192.168.10.12", "10.2.0.3", "192.168.4.1"):
        assert discovery.reply_to_peer((peer, 50222), IPv4Address("0.0.0.0"), 5030, NONCE, KEY)
        address = IPv4Address(routes[peer]).packed
        body = discovery.RESPONSE + NONCE + address + (5030).to_bytes(2, "big")
        assert sent[-1] == ((peer, 50222), body + hmac.digest(KEY, body, "sha256"))
    assert not discovery.reply_to_peer(("10.2.0.3", 50222), IPv4Address("192.168.10.5"), 5030, NONCE, KEY)
    assert not discovery.reply_to_peer(("172.17.0.12", 50222), IPv4Address("0.0.0.0"), 5030, NONCE, KEY)
    assert len(sent) == 3

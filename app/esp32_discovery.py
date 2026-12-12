"""Authenticated IPv4 discovery for the physical ESP32 upload endpoint."""

import hmac
import re
import socket
import threading
import time
from ipaddress import IPv4Address, IPv4Network


PORT = 45831
REQUEST = b"AVQ1"
RESPONSE = b"AVR1"
NONCE_BYTES = 16
MAC_BYTES = 32
REQUEST_BYTES = 4 + NONCE_BYTES + 4 + MAC_BYTES
OBSERVATION_TTL = 90
PRIVATE_NETWORKS = tuple(IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def private(address):
    return any(address in network for network in PRIVATE_NETWORKS)


def authenticate(packet, peer, key):
    if len(packet) != REQUEST_BYTES or packet[:4] != REQUEST or packet[20:24] != peer.packed:
        return None
    body, signature = packet[:-MAC_BYTES], packet[-MAC_BYTES:]
    if hmac.compare_digest(hmac.digest(key, body, "sha256"), signature):
        return body[4:20]
    return None


def reply_to_peer(target, http_address, http_port, nonce, key):
    # The OS selects the route for this peer. The controller checks the signed
    # address against the datagram source before it uses the HTTP endpoint.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reply:
        reply.settimeout(0.25)
        reply.connect(target)
        source = IPv4Address(reply.getsockname()[0])
        if not private(source) or (not http_address.is_unspecified and source != http_address):
            return False
        body = RESPONSE + nonce + source.packed + http_port.to_bytes(2, "big")
        reply.send(body + hmac.digest(key, body, "sha256"))
    return True


class CameraObservation:
    """Share the last authenticated camera address between UDP and HTTP threads."""

    def __init__(self):
        self._lock = threading.Lock()
        self._address = None
        self._expires_at = 0

    def record(self, address):
        with self._lock:
            self._address = address
            self._expires_at = time.monotonic() + OBSERVATION_TTL

    def current(self):
        with self._lock:
            return self._address if time.monotonic() < self._expires_at else None


class DiscoveryResponder:
    """Run one bounded UDP responder for a live HTTP listener."""

    def __init__(self, host, http_port, token, logger, *, udp_port=PORT, camera=None):
        self.host = host
        self.http_port = http_port
        self.token = token
        self.logger = logger
        self.udp_port = udp_port
        self.camera = camera
        self._thread = None
        self._stop = threading.Event()

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return True
        try:
            http_address = IPv4Address(self.host)
        except ValueError:
            self.logger.warning("ESP32 discovery requires an IPv4 HTTP bind address.")
            return False
        if not (http_address.is_unspecified or private(http_address)):
            self.logger.info("ESP32 discovery is disabled for this HTTP bind address. Use a private IPv4 address or --host 0.0.0.0.")
            return False
        if not 1 <= self.http_port <= 65535 or not re.fullmatch(r"[A-Za-z0-9_-]{32,}", self.token or ""):
            self.logger.warning("ESP32 discovery is disabled. Check the HTTP port and the existing shared upload token configuration.")
            return False
        listener = None
        try:
            listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(("0.0.0.0", self.udp_port))
            listener.settimeout(0.25)
            self._stop.clear()
            thread = threading.Thread(target=self._serve, args=(listener, http_address, self.token.encode("ascii")),
                                      name="esp32-discovery", daemon=True)
            thread.start()
        except (OSError, RuntimeError) as exc:
            if listener is not None:
                listener.close()
            self.logger.warning("ESP32 discovery could not start on UDP %d: %s. HTTP service remains available.",
                                self.udp_port, exc)
            return False
        self._thread = thread
        self.logger.info("ESP32 discovery listening on UDP %d for HTTP port %d.", self.udp_port, self.http_port)
        return True

    def close(self):
        if self._thread is not None:
            self._stop.set()
            self._thread.join()
            self._thread = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.close()

    def _serve(self, listener, http_address, key):
        seen = {}
        with listener:
            while not self._stop.is_set():
                try:
                    packet, target = listener.recvfrom(REQUEST_BYTES + 1)
                except socket.timeout:
                    continue
                except OSError as exc:
                    if getattr(exc, "winerror", None) in {10040, 10054}:
                        continue  # Windows reports oversized datagrams and UDP ICMP this way.
                    self.logger.warning("ESP32 discovery stopped receiving UDP packets: %s", exc)
                    return
                peer = IPv4Address(target[0])
                if not private(peer):
                    continue
                nonce = authenticate(packet, peer, key)
                if nonce is None:
                    continue
                now = time.monotonic()
                while seen and next(iter(seen.values())) <= now:
                    del seen[next(iter(seen))]
                if nonce in seen or len(seen) >= 512:
                    continue
                try:
                    if reply_to_peer(target, http_address, self.http_port, nonce, key):
                        if self.camera is not None:
                            self.camera.record(peer)
                        seen[nonce] = time.monotonic() + OBSERVATION_TTL
                except OSError:
                    # A Wi-Fi or Ethernet route can disappear while a request is in flight.
                    continue

"""Tests for lambdas/network_canary/handler.py (real localhost UDP socket)."""
import socket
import struct
from unittest.mock import patch

import pytest

from lambdas.network_canary import handler as h


@pytest.fixture
def rx():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(0.5)
    yield s
    s.close()


def _drain(s):
    out = []
    try:
        while True:
            out.append(s.recvfrom(4096)[0])
    except socket.timeout:
        return out


def test_sends_all_datagrams_with_header_seq_and_size(rx):
    port = rx.getsockname()[1]
    res = h.handler({"target_ip": "127.0.0.1", "port": port, "count": 20,
                     "payload_size": 300, "pacing": 0})
    got = _drain(rx)
    # Guard against vacuous assertions if sendto failed silently
    assert res["sent"] == 20, f"Expected 20 sent, got {res['sent']}, errors: {res['errors']}"
    assert len(got) == 20
    assert all(len(d) == 300 and d[:8] == b"GSCANARY" for d in got)
    assert sorted(struct.unpack(">I", d[8:12])[0] for d in got) == list(range(20))
    assert res["failed"] == 0
    assert (res["first_seq"], res["last_seq"]) == (0, 19)
    assert res["target"] == "127.0.0.1" and res["port"] == port
    assert res["payload_size"] == 300 and res["errors"] == {}


def test_defaults_from_env(rx, monkeypatch):
    port = rx.getsockname()[1]
    monkeypatch.setenv("CANARY_TARGET_IP", "127.0.0.1")
    monkeypatch.setenv("CANARY_PORT", str(port))
    res = h.handler({"count": 3, "pacing": 0})
    # Guard against sendto failures
    assert res["sent"] == 3, f"Expected 3 sent, got {res['sent']}, errors: {res['errors']}"
    assert res["payload_size"] == 1000
    assert [len(d) for d in _drain(rx)] == [1000] * 3


def test_send_errors_are_counted(rx):
    port = rx.getsockname()[1]
    real = socket.socket.sendto
    calls = {"n": 0}

    def flaky(self, data, addr):
        calls["n"] += 1
        if calls["n"] % 2 == 0:
            raise OSError("boom")
        return real(self, data, addr)

    with patch.object(socket.socket, "sendto", flaky):
        res = h.handler({"target_ip": "127.0.0.1", "port": port, "count": 10,
                         "payload_size": 100, "pacing": 0})
    # Flaky sends alternating success/fail: 5 succeed, 5 fail
    assert res["sent"] == 5, f"Expected 5 sent, got {res['sent']}, errors: {res['errors']}"
    assert res["failed"] == 5
    assert res["errors"] == {"OSError: boom": 5}
    assert len(_drain(rx)) == 5


@pytest.mark.parametrize("ev", [
    {"payload_size": 1401},
    {"payload_size": 11},
    {"count": 0},
    {"count": -1},
    {"count": "x"},
    {"port": 0},
    {"port": 70000},
    {"port": "abc"},
    {"pacing": -0.1},
    {"pacing": 5},
    {"target_ip": "not-an-ip"},
])
def test_validation_rejects_bad_input(ev):
    ev = {"target_ip": "127.0.0.1", **ev}
    with patch.object(socket.socket, "sendto") as send:
        with pytest.raises(h.ValidationError):
            h.handler(ev)
        send.assert_not_called()


def test_missing_target_rejected(monkeypatch):
    monkeypatch.delenv("CANARY_TARGET_IP", raising=False)
    with pytest.raises(h.ValidationError, match="target_ip"):
        h.handler({})


# --- vita49 framing: validated against the REAL listener parser ---------------
import importlib.util  # noqa: E402
from pathlib import Path  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "sync_receiver_listen",
    Path(__file__).resolve().parent.parent / "scripts" / "sync_receiver_listen.py")
_listen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_listen)
extract_frame_payload = _listen.extract_frame_payload


def test_vita49_datagrams_accepted_by_real_listener_parser(rx):
    port = rx.getsockname()[1]
    res = h.handler({"target_ip": "127.0.0.1", "port": port, "count": 25,
                     "payload_size": 1000, "pacing": 0, "vita49": True})
    got = _drain(rx)
    # Guard against vacuous truth if no datagrams received
    assert res["sent"] == 25, f"Expected 25 sent, got {res['sent']}, errors: {res['errors']}"
    assert len(got) == 25 and res["vita49"] is True
    total = 0
    for d in got:
        assert len(d) <= 1400 and len(d) % 4 == 0
        payload = extract_frame_payload(d)
        assert payload is not None
        assert payload == d[28:]
        assert payload[:8] == b"GSCANARY"
        total += len(payload)
    assert sorted(struct.unpack(">I", extract_frame_payload(d)[8:12])[0]
                  for d in got) == list(range(25))
    assert total == res["expected_listener_payload_bytes"] == 25 * (1000 - 28)


def test_vita49_size_rounded_to_multiple_of_four(rx):
    port = rx.getsockname()[1]
    res = h.handler({"target_ip": "127.0.0.1", "port": port, "count": 2,
                     "payload_size": 1003, "pacing": 0, "vita49": True})
    got = _drain(rx)
    assert res["payload_size"] == 1000
    assert all(len(d) == 1000 and extract_frame_payload(d) for d in got)


def test_vita49_header_fields():
    d = h.build_vita49_datagram(7, 100)
    header = int.from_bytes(d[:4], "big")
    assert header >> 28 == 1 and header & 0xFFFF == 25
    assert len(d) == 100


def test_vita49_too_small_or_non_bool_rejected():
    with patch.object(socket.socket, "sendto") as send:
        with pytest.raises(h.ValidationError):
            h.handler({"target_ip": "127.0.0.1", "payload_size": 36, "vita49": True})
        with pytest.raises(h.ValidationError):
            h.handler({"target_ip": "127.0.0.1", "vita49": "yes"})
        send.assert_not_called()


def test_plain_datagram_rejected_by_listener_parser(rx):
    """Documents current (default) behaviour: no VITA-49 header -> dropped."""
    port = rx.getsockname()[1]
    res = h.handler({"target_ip": "127.0.0.1", "port": port, "count": 5,
                     "payload_size": 300, "pacing": 0})
    got = _drain(rx)
    # Guard against vacuous truth — ensure datagrams were sent before checking parser
    assert res["sent"] == 5, f"Expected 5 sent, got {res['sent']}, errors: {res['errors']}"
    assert len(got) == 5 and res["expected_listener_payload_bytes"] == 0
    assert all(extract_frame_payload(d) is None for d in got)


# --- dtls_replay mode ----------------------------------------------------------
import threading  # noqa: E402
import time  # noqa: E402

FAKE_HELLO = bytes([0x16, 0xFE, 0xFF, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0x82]) + bytes(range(130))


def _record(hs_type, version=b"\xfe\xff", ctype=0x16):
    """13-byte DTLS record header + handshake type byte + padding."""
    return bytes([ctype]) + version + bytes(10) + bytes([hs_type]) + bytes(20)


@pytest.fixture
def hello_file(tmp_path, monkeypatch):
    p = tmp_path / "clienthello.bin"
    p.write_bytes(FAKE_HELLO)
    monkeypatch.setattr(h, "CLIENTHELLO_PATH", str(p))
    return p


class FakeServer:
    """UDP server on 127.0.0.1 answering after `answer_on` received datagrams."""

    def __init__(self, reply=None, answer_on=1, reply_from_other=False):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(3)
        self.port = self.sock.getsockname()[1]
        self.reply, self.answer_on, self.other = reply, answer_on, reply_from_other
        self.received = []
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()

    def _run(self):
        other = None
        if self.other:
            other = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            other.bind(("127.0.0.1", 0))
        try:
            while True:
                data, addr = self.sock.recvfrom(4096)
                self.received.append((time.monotonic(), data))
                if self.reply is not None and len(self.received) >= self.answer_on:
                    (other or self.sock).sendto(self.reply, addr)
        except OSError:
            pass
        finally:
            if other:
                other.close()

    def close(self):
        self.sock.close()
        self.t.join(timeout=2)


def _replay(srv, **kw):
    ev = {"mode": "dtls_replay", "target_ip": "127.0.0.1", "port": srv.port,
          "timeout_s": 0.3, **kw}
    return h.handler(ev)


@pytest.mark.parametrize("hs_type,version", [
    (3, b"\xfe\xff"), (3, b"\xfe\xfd"), (2, b"\xfe\xfd"), (2, b"\xfe\xff")])
def test_dtls_replay_pass_on_hello_verify_or_server_hello(hello_file, hs_type, version):
    srv = FakeServer(reply=_record(hs_type, version))
    try:
        res = _replay(srv)
    finally:
        srv.close()
    assert res["result"] == "pass"
    assert (res["content_type"], res["handshake_type"]) == (22, hs_type)
    assert res["reply_bytes"] == len(_record(hs_type))
    assert res["source"] == f"127.0.0.1:{srv.port}"
    assert res["attempt"] == 1
    assert res["latency_ms"] is not None and res["latency_ms"] >= 0
    # the exact fixture bytes went on the wire, once
    assert [d for _, d in srv.received] == [FAKE_HELLO]


@pytest.mark.parametrize("reply,ctype,hs", [
    (_record(1), 22, 1),                       # ClientHello type: not a server answer
    (_record(3, version=b"\x03\x03"), 22, 3),      # TLS version, not DTLS
    (_record(3, ctype=0x15), 21, None),        # alert record
    (b"garbage-not-dtls-at-all", 0x67, None),
])
def test_dtls_replay_fail_on_other_replies(hello_file, reply, ctype, hs):
    srv = FakeServer(reply=reply)
    try:
        res = _replay(srv)
    finally:
        srv.close()
    assert res["result"] == "fail"
    assert res["content_type"] == ctype
    assert res["handshake_type"] == hs
    assert res["reply_bytes"] == len(reply)


def test_dtls_replay_no_reply_retransmits_with_timing(hello_file):
    srv = FakeServer(reply=None)
    t0 = time.monotonic()
    try:
        res = _replay(srv, attempts=3, timeout_s=0.2)
        elapsed = time.monotonic() - t0
        time.sleep(0.1)
    finally:
        srv.close()
    assert res["result"] == "no_reply"
    assert res["reply_bytes"] == 0 and res["source"] is None
    assert len(srv.received) == 3
    assert all(d == FAKE_HELLO for _, d in srv.received)
    gaps = [b[0] - a[0] for a, b in zip(srv.received, srv.received[1:])]
    assert all(g >= 0.15 for g in gaps)
    assert elapsed >= 0.55


def test_dtls_replay_answer_on_retransmit_reports_attempt(hello_file):
    srv = FakeServer(reply=_record(3), answer_on=2)
    try:
        res = _replay(srv, attempts=3, timeout_s=0.2)
    finally:
        srv.close()
    assert res["result"] == "pass"
    assert res["attempt"] == 2
    assert len(srv.received) == 2


def test_dtls_replay_wrong_source(hello_file):
    srv = FakeServer(reply=_record(3), reply_from_other=True)
    try:
        res = _replay(srv)
    finally:
        srv.close()
    assert res["result"] == "wrong_source"
    assert res["source"] != f"127.0.0.1:{srv.port}"
    assert res["source"].startswith("127.0.0.1:")


def test_dtls_replay_defaults_from_env(hello_file, monkeypatch):
    srv = FakeServer(reply=_record(2))
    monkeypatch.setenv("CANARY_TARGET_IP", "127.0.0.1")
    monkeypatch.setenv("CANARY_PORT", str(srv.port))
    try:
        res = h.handler({"mode": "dtls_replay", "timeout_s": 0.3})
    finally:
        srv.close()
    assert res["result"] == "pass" and res["port"] == srv.port


@pytest.mark.parametrize("ev", [
    {"attempts": 0}, {"attempts": 11}, {"attempts": "x"}, {"timeout_s": 0},
    {"timeout_s": 11}, {"timeout_s": True}, {"port": 0}, {"target_ip": "nope"},
])
def test_dtls_replay_validation(hello_file, ev):
    with patch.object(socket.socket, "sendto") as send:
        with pytest.raises(h.ValidationError):
            h.handler({"mode": "dtls_replay", "target_ip": "127.0.0.1",
                       "port": 9999, **ev})
        send.assert_not_called()


def test_unknown_mode_rejected():
    with pytest.raises(h.ValidationError, match="mode"):
        h.handler({"mode": "bogus", "target_ip": "127.0.0.1"})


def test_dtls_replay_rejects_wrong_size_fixture(tmp_path, monkeypatch):
    p = tmp_path / "short.bin"
    p.write_bytes(b"\x16\xfe\xff")
    monkeypatch.setattr(h, "CLIENTHELLO_PATH", str(p))
    with pytest.raises(RuntimeError, match="143"):
        h.handler({"mode": "dtls_replay", "target_ip": "127.0.0.1", "port": 9})


def test_plain_udp_mode_still_default(rx):
    res = h.handler({"target_ip": "127.0.0.1", "port": rx.getsockname()[1], "count": 2,
                     "pacing": 0})
    assert res["sent"] == 2

def test_real_clienthello_fixture_size_hash_and_dtls_header():
    import hashlib
    from pathlib import Path
    data = Path(h.__file__).with_name("clienthello_contact9.bin").read_bytes()
    assert len(data) == h.CLIENTHELLO_LEN == 143
    assert hashlib.sha256(data).hexdigest() == "cd8697ecfac0d9b8ac921e64dc3210a8d58e4edf26a1e288eec3e301c933bc14"
    assert data[0] == 0x16 and data[1:3] == b"\xfe\xff"
    assert int.from_bytes(data[11:13], "big") == 0x0082

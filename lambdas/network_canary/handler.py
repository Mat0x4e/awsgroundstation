"""TEMPORARY network canary: sends UDP datagrams to the sync receiver.

Runs inside the VPC, wearing the endpoint SG (the one the Ground Station
X-ENI wears), to validate the security-group path (endpoint SG -> instance SG)
before a paid contact. No AWS SDK calls, no internet: UDP only.

Event (all optional):
    target_ip     str   default env CANARY_TARGET_IP
    port          int   default env CANARY_PORT (55888), 1..65535
    count         int   default 100, 1..MAX_COUNT
    payload_size  int   default 1000, HEADER_LEN..1400 bytes
    pacing        float default 0.001 s between datagrams, 0..MAX_PACING

    vita49        bool  default false. True: prefix each datagram with a VITA-49
                  Signal Data header the receiver listener accepts; payload_size
                  is then the total datagram length, rounded down to a multiple
                  of 4. Response field expected_listener_payload_bytes = bytes
                  the listener should write to combined.cadu.

Fixture clienthello_contact9.bin: first 143 bytes of contact #9 raw_capture.bin,
SHA-256 cd8697ecfac0d9b8ac921e64dc3210a8d58e4edf26a1e288eec3e301c933bc14.

NOTE (R9.4): these plain-UDP datagrams validate ONLY the security-group path
against a DDX receiver; they are not a DTLS handshake and the receiver drops them.
Use mode "dtls_replay" (see dtls_replay()) to validate the receiver answers DTLS.

Datagram: MAGIC (b'GSCANARY') + 4-byte big-endian sequence, zero padded.
"""
import ipaddress
import os
import socket
import struct
import time

MAGIC = b"GSCANARY"
HEADER_LEN = len(MAGIC) + 4
MAX_PAYLOAD = 1400
MAX_COUNT = 100000
MAX_PACING = 1.0
DEFAULT_PORT = 55888
DEFAULT_COUNT = 100
DEFAULT_PAYLOAD = 1000
DEFAULT_PACING = 0.001


class ValidationError(ValueError):
    """Raised for invalid event parameters."""


def _int(value, name):
    if isinstance(value, bool):
        raise ValidationError(f"{name} must be an integer")
    try:
        if isinstance(value, float) and not value.is_integer():
            raise ValueError
        return int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{name} must be an integer, got {value!r}")


def parse_params(event):
    event = event or {}
    target = event.get("target_ip") or os.environ.get("CANARY_TARGET_IP")
    if not target:
        raise ValidationError("target_ip missing (event or CANARY_TARGET_IP)")
    try:
        ipaddress.ip_address(target)
    except ValueError:
        raise ValidationError(f"target_ip is not a valid IP: {target!r}")

    port = _int(event.get("port", os.environ.get("CANARY_PORT", DEFAULT_PORT)), "port")
    if not 1 <= port <= 65535:
        raise ValidationError(f"port must be 1..65535, got {port}")

    count = _int(event.get("count", DEFAULT_COUNT), "count")
    if not 1 <= count <= MAX_COUNT:
        raise ValidationError(f"count must be 1..{MAX_COUNT}, got {count}")

    size = _int(event.get("payload_size", DEFAULT_PAYLOAD), "payload_size")
    if not HEADER_LEN <= size <= MAX_PAYLOAD:
        raise ValidationError(
            f"payload_size must be {HEADER_LEN}..{MAX_PAYLOAD}, got {size}")

    pacing = event.get("pacing", DEFAULT_PACING)
    if isinstance(pacing, bool) or not isinstance(pacing, (int, float)):
        raise ValidationError(f"pacing must be a number, got {pacing!r}")
    if not 0 <= pacing <= MAX_PACING:
        raise ValidationError(f"pacing must be 0..{MAX_PACING}, got {pacing}")

    return target, port, count, size, float(pacing)


def build_datagram(seq, size):
    return (MAGIC + struct.pack(">I", seq)).ljust(size, b"\x00")


VITA49_HEADER_LEN = 28          # 7 words, as assumed by sync_receiver_listen
VITA49_PKT_TYPE_SIGNAL_DATA = 1
# Flag bits that make the listener derive a 7-word header (design 5.4): type 1 has
# a stream id (1 word); C (class id, 2) + TSI != 0 (1) + TSF != 0 (2) -> 1+1+2+1+2.
VITA49_FLAGS_7WORD = (1 << 27) | (1 << 22) | (1 << 20)
VITA49_MIN_SIZE = VITA49_HEADER_LEN + HEADER_LEN


def vita49_size(size):
    """Total datagram length for vita49 framing: multiple of 4, >= minimum."""
    size -= size % 4
    if size < VITA49_MIN_SIZE:
        raise ValidationError(
            f"payload_size must be >= {VITA49_MIN_SIZE} with vita49, got {size}")
    return size


def build_vita49_datagram(seq, size):
    """Signal Data header (type 1, size in 32-bit words incl. header) + 28-byte
    header (words 1..6: word 1 = sequence counter, rest zero) + canary payload.
    `size` must already be a multiple of 4 (see vita49_size)."""
    header = (VITA49_PKT_TYPE_SIGNAL_DATA << 28) | VITA49_FLAGS_7WORD | (size // 4)
    head = struct.pack(">I", header) + struct.pack(">I", seq & 0xFFFFFFFF)
    head = head.ljust(VITA49_HEADER_LEN, b"\x00")
    return head + build_datagram(seq, size - VITA49_HEADER_LEN)


CLIENTHELLO_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "clienthello_contact9.bin")
CLIENTHELLO_LEN = 143
DEFAULT_ATTEMPTS = 3
DEFAULT_TIMEOUT_S = 1.0
MAX_ATTEMPTS = 10
MAX_TIMEOUT_S = 10.0
DTLS_CT_HANDSHAKE = 22
DTLS_VERSIONS = (b"\xfe\xff", b"\xfe\xfd")      # DTLS 1.0 / 1.2 record version
DTLS_HS_SERVER_HELLO = 2
DTLS_HS_HELLO_VERIFY_REQUEST = 3
DTLS_HS_OFFSET = 13                             # record header is 13 bytes


def parse_replay_params(event):
    """Validate a dtls_replay event: (target, port, attempts, timeout_s)."""
    target = event.get("target_ip") or os.environ.get("CANARY_TARGET_IP")
    if not target:
        raise ValidationError("target_ip missing (event or CANARY_TARGET_IP)")
    try:
        ipaddress.ip_address(target)
    except ValueError:
        raise ValidationError(f"target_ip is not a valid IP: {target!r}")
    port = _int(event.get("port", os.environ.get("CANARY_PORT", DEFAULT_PORT)), "port")
    if not 1 <= port <= 65535:
        raise ValidationError(f"port must be 1..65535, got {port}")
    attempts = _int(event.get("attempts", DEFAULT_ATTEMPTS), "attempts")
    if not 1 <= attempts <= MAX_ATTEMPTS:
        raise ValidationError(f"attempts must be 1..{MAX_ATTEMPTS}, got {attempts}")
    timeout = event.get("timeout_s", DEFAULT_TIMEOUT_S)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValidationError(f"timeout_s must be a number, got {timeout!r}")
    if not 0 < timeout <= MAX_TIMEOUT_S:
        raise ValidationError(f"timeout_s must be >0..{MAX_TIMEOUT_S}, got {timeout}")
    return target, port, attempts, float(timeout)


def classify_dtls_reply(data):
    """-> (result, content_type, handshake_type). result is 'pass' only for a
    DTLS handshake record (version fe ff / fe fd) holding HelloVerifyRequest (3)
    or ServerHello (2); anything else is 'fail'."""
    content_type = data[0] if data else None
    handshake_type = None
    if (len(data) > DTLS_HS_OFFSET and content_type == DTLS_CT_HANDSHAKE
            and data[1:3] in DTLS_VERSIONS):
        handshake_type = data[DTLS_HS_OFFSET]
        if handshake_type in (DTLS_HS_SERVER_HELLO, DTLS_HS_HELLO_VERIFY_REQUEST):
            return "pass", content_type, handshake_type
    elif (len(data) > DTLS_HS_OFFSET and content_type == DTLS_CT_HANDSHAKE):
        handshake_type = data[DTLS_HS_OFFSET]
    return "fail", content_type, handshake_type


def dtls_replay(event):
    """Replay the recorded contact #9 DTLS ClientHello at the receiver and
    classify the first reply. Stateless on the DDX side (a HelloVerifyRequest
    carries a cookie, no session), so repeating it is harmless.
    Event: {mode, target_ip, port, attempts=3, timeout_s=1.0}.
    Result: pass | fail | no_reply | wrong_source, plus reply_bytes, content_type,
    handshake_type, source ('ip:port'), latency_ms, attempt."""
    target, port, attempts, timeout_s = parse_replay_params(event)
    with open(CLIENTHELLO_PATH, "rb") as f:
        hello = f.read()
    if len(hello) != CLIENTHELLO_LEN:
        raise RuntimeError(
            f"clienthello fixture must be {CLIENTHELLO_LEN} bytes, got {len(hello)}")
    out = {"result": "no_reply", "reply_bytes": 0, "content_type": None,
           "handshake_type": None, "source": None, "latency_ms": None,
           "attempt": attempts, "target": target, "port": port}
    sock = socket.socket(socket.AF_INET6 if ":" in target else socket.AF_INET,
                         socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", 0) if target.startswith("127.") else ("", 0))
    t0 = time.monotonic()
    try:
        for attempt in range(1, attempts + 1):
            sock.sendto(hello, (target, port))
            sock.settimeout(timeout_s)
            try:
                data, addr = sock.recvfrom(4096)
            except socket.timeout:
                continue
            latency = round((time.monotonic() - t0) * 1000, 1)
            out.update(reply_bytes=len(data), source=f"{addr[0]}:{addr[1]}",
                       latency_ms=latency, attempt=attempt)
            if addr[0] != target or addr[1] != port:
                out["result"] = "wrong_source"
                return out
            result, ctype, hstype = classify_dtls_reply(data)
            out.update(result=result, content_type=ctype, handshake_type=hstype)
            return out
    finally:
        sock.close()
    return out


def handler(event, context=None):
    mode = (event or {}).get("mode")
    if mode == "dtls_replay":
        return dtls_replay(event)
    if mode not in (None, "udp"):
        raise ValidationError(f"mode must be 'udp' or 'dtls_replay', got {mode!r}")
    target, port, count, size, pacing = parse_params(event)
    vita49 = (event or {}).get("vita49", False)
    if not isinstance(vita49, bool):
        raise ValidationError(f"vita49 must be a boolean, got {vita49!r}")
    if vita49:
        size = vita49_size(size)
    build = build_vita49_datagram if vita49 else build_datagram
    sent = failed = 0
    errors = {}
    first_seq = last_seq = None
    sock = socket.socket(socket.AF_INET6 if ":" in target else socket.AF_INET,
                         socket.SOCK_DGRAM)
    # Windows requires explicit bind before sendto, and for loopback targets the
    # socket must bind to 127.0.0.1 (not 0.0.0.0, which picks the primary NIC).
    # Linux auto-binds and doesn't have this issue, but explicit bind is harmless.
    if target.startswith("127."):
        sock.bind(("127.0.0.1", 0))
    else:
        sock.bind(("", 0))
    try:
        for seq in range(count):
            try:
                sock.sendto(build(seq, size), (target, port))
                sent += 1
                if first_seq is None:
                    first_seq = seq
                last_seq = seq
            except OSError as exc:
                failed += 1
                key = f"{type(exc).__name__}: {exc}"
                errors[key] = errors.get(key, 0) + 1
            if pacing and seq < count - 1:
                time.sleep(pacing)
    finally:
        sock.close()
    return {
        "sent": sent,
        "failed": failed,
        "target": target,
        "port": port,
        "payload_size": size,
        "vita49": vita49,
        "expected_listener_payload_bytes":
            sent * (size - VITA49_HEADER_LEN) if vita49 else 0,
        "first_seq": first_seq,
        "last_seq": last_seq,
        "errors": errors,
    }

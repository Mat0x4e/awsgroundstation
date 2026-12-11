"""Dry-run sender of framed VITA-49 datagrams to the receiver's loopback listener.

Deployed to /opt/scripts/sync_receiver_inject.py on the sync receiver instance
and run over SSM during the dry run (.kiro/specs/sync-receiver-ddx/design.md
9.2 steps 3 and 5b). It plays the part of the dataflow endpoint application
(DDX): it sends datagrams to 127.0.0.1:<port> (the listener's LAN port), so the
real listener, segments, status file and finish path are exercised without a
Ground Station contact.

    sync_receiver_inject.py --port 50000 --variants all --count 100
    sync_receiver_inject.py --port 50000 --variants seven_word --count 200000 \
        --rate-bps 200000000      # rate test: afterwards check UdpRcvbufErrors

Variants (round-robin, ``--count`` datagrams of EACH variant):
    seven_word   type 1, class id, TSI, TSF: the 7-word (28-byte) header
    no_class_id  type 1, no class id: a 5-word header (a fixed-28 parser fails)
    trailer      type 1, class id, trailer word: payload excludes the trailer
    context      type 4 context packet: counted, never written
    truncated    header declares more words than the datagram carries

On stdout it prints ONE JSON object: what was sent and the counters the listener
must show for it (``expected``, same names as segment.json), so the dry run can
compare them with ``segment.json`` and ``status.json``. Only loopback is ever
addressed. Python 3.9 compatible (runs on the Amazon Linux 2023 instance).
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import time

LOOPBACK = "127.0.0.1"
CCSDS_ASM = bytes.fromhex("1ACFFC1D")  # attached sync marker at the start of a frame
VARIANTS = ("seven_word", "no_class_id", "trailer", "context", "truncated")
DEFAULT_PAYLOAD_WORDS = 32
MAX_DATAGRAM = 65507

# variant -> (type, C, T, TSI, TSF)
_FLAGS = {
    "seven_word": (1, 1, 0, 1, 1),
    "no_class_id": (1, 0, 0, 1, 1),
    "trailer": (1, 1, 1, 1, 1),
    "context": (4, 1, 0, 1, 1),
    "truncated": (1, 1, 0, 1, 1),
}


def header_words(pkt_type: int, c: int, tsi: int, tsf: int) -> int:
    """Header length in words; the formula of design 5.4 (stream id on types 1 and 3)."""
    return (
        1
        + (1 if pkt_type in (1, 3) else 0)
        + (2 if c else 0)
        + (1 if tsi else 0)
        + (2 if tsf else 0)
    )


def make_payload(seq: int, words: int) -> bytes:
    """Deterministic payload: sync marker, then the sequence number repeated."""
    body = bytearray()
    body += CCSDS_ASM
    while len(body) < words * 4:
        body += (seq & 0xFFFFFFFF).to_bytes(4, "big")
    return bytes(body[: words * 4])


def build_datagram(variant: str, seq: int, payload_words: int = DEFAULT_PAYLOAD_WORDS):
    """Return (datagram bytes, payload bytes the listener must extract or b"")."""
    if variant not in _FLAGS:
        raise ValueError("unknown variant %r" % variant)
    if payload_words < 1:
        raise ValueError("payload_words must be >= 1")
    pkt_type, c, t, tsi, tsf = _FLAGS[variant]
    hdr = header_words(pkt_type, c, tsi, tsf)
    payload = make_payload(seq, payload_words)
    size_words = hdr + payload_words + (1 if t else 0)
    if size_words > 0xFFFF or size_words * 4 > MAX_DATAGRAM:
        raise ValueError("datagram too large (payload_words=%d)" % payload_words)
    word0 = (
        (pkt_type << 28) | (c << 27) | (t << 26) | (tsi << 22) | (tsf << 20) | size_words
    )
    # Words after the first carry stream id / class id / timestamps; values are
    # arbitrary, the listener only counts them.
    other = bytearray()
    for i in range(hdr - 1):
        other += ((0x10000000 + seq + i) & 0xFFFFFFFF).to_bytes(4, "big")
    trailer = (0xE0000000).to_bytes(4, "big") if t else b""
    packet = word0.to_bytes(4, "big") + bytes(other) + payload + trailer
    if variant == "truncated":
        # The header still declares the full size; half of the payload is missing.
        packet = packet[: len(packet) - (payload_words // 2 + 1) * 4]
        return packet, b""
    if variant == "context":
        return packet, b""
    return packet, payload


def _empty_expected() -> dict:
    return {
        "packets": 0,
        "bytes": 0,
        "frames": 0,
        "bytes_written": 0,
        "context": 0,
        "padded": 0,
        "drops": {"unsupported": 0, "malformed": 0, "empty": 0, "truncated": 0},
    }


def plan(variants, count: int, payload_words: int = DEFAULT_PAYLOAD_WORDS):
    """Yield (variant, datagram) round-robin: `count` datagrams of each variant."""
    seq = 0
    for _ in range(count):
        for v in variants:
            seq += 1
            yield v, build_datagram(v, seq, payload_words)[0]


def expected_counters(variants, count: int, payload_words: int = DEFAULT_PAYLOAD_WORDS) -> dict:
    """Counters the listener must report after receiving everything `plan` yields."""
    exp = _empty_expected()
    for v in variants:
        packet, payload = build_datagram(v, 1, payload_words)
        exp["packets"] += count
        exp["bytes"] += count * len(packet)
        if v == "context":
            exp["context"] += count
        elif v == "truncated":
            exp["drops"]["truncated"] += count
        else:
            exp["frames"] += count
            exp["bytes_written"] += count * len(payload)
    return exp


def parse_variants(text: str):
    if text == "all":
        return list(VARIANTS)
    names = [x.strip() for x in text.split(",") if x.strip()]
    bad = [n for n in names if n not in VARIANTS]
    if bad or not names:
        raise ValueError("unknown variants %s (valid: all, %s)" % (bad or [text], ", ".join(VARIANTS)))
    return names


def send(port: int, variants, count: int, payload_words: int = DEFAULT_PAYLOAD_WORDS,
         rate_bps: float = 0.0, sock=None) -> dict:
    """Send the plan to 127.0.0.1:<port>; return the summary dict."""
    own = sock is None
    if own:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Bind the sender explicitly: on a multi-NIC Windows host an unbound UDP socket
        # picks its source from the primary NIC and sendto(127.0.0.1) fails with
        # WinError 10049 (same root cause as the network canary fix 73c8ef1).
        # Harmless on Linux (AL2023). The target is always loopback.
        sock.bind((LOOPBACK, 0))
    sent = {v: 0 for v in variants}
    start = time.monotonic()
    sent_bits = 0
    try:
        for v, packet in plan(variants, count, payload_words):
            sock.sendto(packet, (LOOPBACK, port))
            sent[v] += 1
            sent_bits += len(packet) * 8
            if rate_bps > 0:
                # pace so that cumulative bits / elapsed time stays at rate_bps
                ahead = sent_bits / rate_bps - (time.monotonic() - start)
                if ahead > 0:
                    time.sleep(ahead)
    finally:
        if own:
            sock.close()
    return {
        "host": LOOPBACK,
        "port": port,
        "variants": list(variants),
        "count_per_variant": count,
        "payload_words": payload_words,
        "sent": sent,
        "expected": expected_counters(variants, count, payload_words),
        "elapsed_s": round(time.monotonic() - start, 3),
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=50000, help="listener LAN port on 127.0.0.1")
    p.add_argument("--variants", default="all", help="'all' or a comma list of: " + ", ".join(VARIANTS))
    p.add_argument("--count", type=int, default=10, help="datagrams of EACH variant")
    p.add_argument("--payload-words", type=int, default=DEFAULT_PAYLOAD_WORDS)
    p.add_argument("--rate-bps", type=float, default=0.0, help="pace the send (bits/s); 0 = as fast as possible")
    args = p.parse_args(argv)
    if not 1 <= args.port <= 65535:
        p.error("port out of range")
    if args.count < 1:
        p.error("count must be >= 1")
    try:
        variants = parse_variants(args.variants)
        summary = send(args.port, variants, args.count, args.payload_words, args.rate_bps)
    except ValueError as e:
        p.error(str(e))
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())

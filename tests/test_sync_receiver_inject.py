"""Tests for scripts/sync_receiver_inject.py (task 4.1).

The injector's datagrams are fed to the REAL listener parser / ServiceListener
(scripts/sync_receiver_listen.py, task 1.1) and the listener's counters must equal
the counts the injector declares, per variant. All sockets bind 127.0.0.1.
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

import scripts.sync_receiver_inject as inj
import scripts.sync_receiver_listen as lis

ALL = list(inj.VARIANTS)
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sync_receiver_inject.py"


def _counters_for(variants, count, words=inj.DEFAULT_PAYLOAD_WORDS):
    c = lis.Counters()
    payloads = []
    for _v, packet in inj.plan(variants, count, words):
        r = lis.parse_packet(packet)
        c.record(packet, r)
        if r.kind == "frame":
            payloads.append(r.payload)
    return c, payloads


@pytest.mark.parametrize("variant", ALL)
def test_each_variant_lands_in_its_own_listener_counter(variant):
    c, payloads = _counters_for([variant], 7)
    d = c.to_dict()
    expect_frames = 7 if variant in ("seven_word", "no_class_id", "trailer") else 0
    assert d["frames"] == expect_frames
    assert d["context"] == (7 if variant == "context" else 0)
    assert d["drops"]["truncated"] == (7 if variant == "truncated" else 0)
    assert sum(d["drops"].values()) == d["drops"]["truncated"]  # no other reason
    assert d["packets"] == 7
    assert len(payloads) == expect_frames


@pytest.mark.parametrize("variant", ["seven_word", "no_class_id", "trailer"])
def test_listener_extracts_exactly_the_injected_payload(variant):
    # A fixed-28 parser would return other bytes for no_class_id and trailer.
    for seq in (1, 2, 99):
        packet, payload = inj.build_datagram(variant, seq, 16)
        r = lis.parse_packet(packet)
        assert r.kind == "frame"
        assert r.payload == payload
        assert payload.startswith(inj.CCSDS_ASM)


def test_variants_carry_the_distinct_header_shapes():
    seen = {}
    for v in ALL:
        packet, _ = inj.build_datagram(v, 1)
        seen[v] = lis.parse_packet(packet).key
    assert seen["seven_word"] == (1, 1, 0, 1, 1)
    assert seen["no_class_id"] == (1, 0, 0, 1, 1)
    assert seen["trailer"] == (1, 1, 1, 1, 1)
    assert seen["context"][0] == 4
    assert seen["truncated"] == (1, 1, 0, 1, 1)
    # the 7-word variant really is 28 bytes of header
    pkt, payload = inj.build_datagram("seven_word", 1, 8)
    assert len(pkt) - len(payload) == 28


def test_expected_counters_equal_listener_counters_for_all_variants():
    c, _ = _counters_for(ALL, 13, 20)
    assert inj.expected_counters(ALL, 13, 20) == {
        k: v for k, v in c.to_dict().items() if k != "header_stats"
    }


def test_mixed_counts_scale_linearly():
    c, _ = _counters_for(["seven_word", "context", "truncated"], 5, 8)
    d = c.to_dict()
    assert (d["frames"], d["context"], d["drops"]["truncated"], d["packets"]) == (5, 5, 5, 15)
    assert d["bytes_written"] == 5 * 8 * 4


def test_send_over_real_loopback_socket_matches_listener_counters():
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(2.0)
    port = rx.getsockname()[1]
    try:
        summary = inj.send(port, ALL, 4, 12)
        c = lis.Counters()
        for _ in range(4 * len(ALL)):
            data, addr = rx.recvfrom(65535)
            assert addr[0] == "127.0.0.1"
            c.record(data, lis.parse_packet(data))
    finally:
        rx.close()
    assert summary["sent"] == {v: 4 for v in ALL}
    got = c.to_dict()
    got.pop("header_stats")
    assert got == summary["expected"]
    assert summary["expected"]["frames"] == 12 and summary["expected"]["context"] == 4


def test_segment_json_of_real_service_listener_matches_expected(tmp_path):
    spool, status = tmp_path / "spool", tmp_path / "run"
    status.mkdir()
    L = lis.ServiceListener("127.0.0.1", 50000, spool, status)
    for _v, packet in inj.plan(ALL, 6, 10):
        L.on_datagram(packet)
    L.shutdown()
    segs = [p for p in spool.iterdir() if p.is_dir()]
    assert len(segs) == 1 and segs[0].name.startswith("unassigned")
    meta = json.loads((segs[0] / "segment.json").read_text())
    exp = inj.expected_counters(ALL, 6, 10)
    for k in ("packets", "bytes", "frames", "bytes_written", "context", "padded", "drops"):
        assert meta[k] == exp[k], k
    # the raw tee holds every datagram, the cadu only the frame payloads
    assert (segs[0] / "combined.cadu").stat().st_size == exp["bytes_written"]
    assert (segs[0] / "raw_capture.bin").stat().st_size == exp["bytes"]


def test_rate_limit_paces_the_send():
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    try:
        pkt_bits = len(inj.build_datagram("seven_word", 1, 32)[0]) * 8
        n = 20
        rate = pkt_bits * n / 0.5  # the whole plan should take ~0.5 s
        s = inj.send(rx.getsockname()[1], ["seven_word"], n, 32, rate_bps=rate)
    finally:
        rx.close()
    assert 0.4 <= s["elapsed_s"] < 3.0
    fast = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    fast.bind(("127.0.0.1", 0))
    try:
        s2 = inj.send(fast.getsockname()[1], ["seven_word"], n, 32)
    finally:
        fast.close()
    assert s2["elapsed_s"] < 0.3


@pytest.mark.parametrize("text,expected", [
    ("all", ALL),
    ("context,truncated", ["context", "truncated"]),
])
def test_parse_variants(text, expected):
    assert inj.parse_variants(text) == expected


def test_unknown_variant_and_bad_args_are_rejected():
    with pytest.raises(ValueError):
        inj.parse_variants("seven_word,bogus")
    with pytest.raises(ValueError):
        inj.build_datagram("bogus", 1)
    with pytest.raises(ValueError):
        inj.build_datagram("seven_word", 1, 0)


def test_cli_prints_one_json_summary_and_only_targets_loopback():
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(2.0)
    port = rx.getsockname()[1]
    try:
        out = subprocess.run(
            [sys.executable, str(SCRIPT), "--port", str(port), "--variants", "all", "--count", "2"],
            capture_output=True, text=True, timeout=30, check=True,
        ).stdout
        data = json.loads(out)
        assert data["host"] == "127.0.0.1"
        assert data["sent"] == {v: 2 for v in ALL}
        n = 0
        while n < 2 * len(ALL):
            rx.recvfrom(65535)
            n += 1
    finally:
        rx.close()
    assert "--host" not in SCRIPT.read_text().split("def main")[1].split("parse_args")[0]


def test_cli_rejects_unknown_variant():
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "--variants", "nope"],
        capture_output=True, text=True, timeout=30,
    )
    assert r.returncode != 0 and "unknown variants" in r.stderr


def test_script_is_py39_compatible_and_lf_only():
    src = SCRIPT.read_bytes()
    assert b"\r" not in src
    text = src.decode()
    assert "from __future__ import annotations" in text
    import ast
    tree = ast.parse(text, feature_version=(3, 9))
    assert not any(type(n).__name__ == "Match" for n in ast.walk(tree))

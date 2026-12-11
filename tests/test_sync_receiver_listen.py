"""Unit tests for scripts/sync_receiver_listen.py.

Covers:
  - Task 9.1: READY_MARKER written on successful socket.bind();
              RECEIVING_MARKER written on first packet arrival.
  - Task 9.2: --raw-tee writes every raw UDP payload to the tee path AND
              the normal parsed-frame bytes to the main output in the same run.
  - Python 3.9 compatibility: `from __future__ import annotations` is present
                              and no PEP 604 (X | Y) syntax is used at runtime.

Sockets are fully mocked -- no real UDP traffic is opened.  The _MockSocket
helper feeds packets from a fixed list, then sets _shutdown and raises
socket.timeout so main() exits cleanly.
"""

import ast
import socket
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

import scripts.sync_receiver_listen as listener_mod


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

# Minimal valid VITA-49 Signal Data packet (type=1, 7-word header, 4-byte payload).
#   header word 0: top nibble = 1 (Signal Data), low 16 bits = 8 words (size incl. header)
#   8 words Ã— 4 = 32 bytes total; words 1-6 are zero padding; word 7 is the payload.
_HEADER_WORDS = 7
_FRAME_PAYLOAD = b"\xDE\xAD\xBE\xEF"
_PKT_SIZE_WORDS = _HEADER_WORDS + 1  # 8 words
# C=1 (class id), TSI=1, TSF=1 -> 1 + 1 (stream id) + 2 + 1 + 2 = 7 header words.
_FLAGS_7WORD = (1 << 27) | (1 << 22) | (1 << 20)
_VITA49_PKT = (
    ((0x1 << 28) | _FLAGS_7WORD | _PKT_SIZE_WORDS).to_bytes(4, "big")
    + b"\x00" * ((_HEADER_WORDS - 1) * 4)
    + _FRAME_PAYLOAD
)

# A packet that does NOT pass as VITA-49 Signal Data (type != 1) -- raw-tee
# must still capture it, but the parsed output must not.
_NON_SIGNAL_PKT = b"\x40\x00\x00\x04" + b"\xAA\xBB\xCC\xDD" * 3  # type=4 (Context)


class _MockSocket:
    """Feeds packets from a list, then signals shutdown and raises socket.timeout.

    The _shutdown flag is set on the listener module before raising socket.timeout
    so the listen loop exits cleanly on its next iteration check.
    """

    def __init__(self, packets):
        self._packets = list(packets)
        self._idx = 0

    def setsockopt(self, *args, **kwargs):
        pass

    def bind(self, *args, **kwargs):
        pass

    def settimeout(self, *args, **kwargs):
        pass

    def recvfrom(self, bufsize):
        if self._idx < len(self._packets):
            pkt = self._packets[self._idx]
            self._idx += 1
            return pkt, ("127.0.0.1", 12345)
        # All packets delivered -- stop the listen loop.
        listener_mod._shutdown = True
        raise socket.timeout

    def close(self):
        pass


@pytest.fixture(autouse=True)
def reset_shutdown():
    """Reset the module-level _shutdown flag before and after every test."""
    listener_mod._shutdown = False
    yield
    listener_mod._shutdown = False


def _run_main(tmp_path, extra_args=None, packets=None):
    """Run listener_mod.main() with a mocked socket and temp-dir marker paths.

    Returns (output_path, ready_marker_path, receiving_marker_path).
    """
    packets = packets or []
    output_path = tmp_path / "output.cadu"
    ready_marker = tmp_path / "ready"
    receiving_marker = tmp_path / "receiving"

    argv = ["sync_receiver_listen.py", "9000", str(output_path)]
    if extra_args:
        argv.extend(extra_args)

    mock_sock = _MockSocket(packets)

    with (
        patch.object(sys, "argv", argv),
        patch.object(listener_mod, "READY_MARKER", str(ready_marker)),
        patch.object(listener_mod, "RECEIVING_MARKER", str(receiving_marker)),
        patch("socket.socket", return_value=mock_sock),
    ):
        listener_mod.main()

    return output_path, ready_marker, receiving_marker


# ---------------------------------------------------------------------------
# Task 9.1 â€” Readiness markers
# ---------------------------------------------------------------------------


class TestReadyMarker:
    """READY_MARKER is written immediately after socket.bind() succeeds."""

    def test_written_on_bind_with_no_packets(self, tmp_path):
        """The ready marker must exist after main() exits, even with zero packets."""
        _, ready_marker, _ = _run_main(tmp_path, packets=[])
        assert ready_marker.exists(), "READY_MARKER not written after socket.bind()"

    def test_written_on_bind_with_packets(self, tmp_path):
        """The ready marker is still present after packets are processed."""
        _, ready_marker, _ = _run_main(tmp_path, packets=[_VITA49_PKT])
        assert ready_marker.exists(), "READY_MARKER must persist through packet processing"


class TestReceivingMarker:
    """RECEIVING_MARKER is written on first packet arrival; absent with no packets."""

    def test_written_on_first_packet(self, tmp_path):
        """RECEIVING_MARKER appears once the first packet has been processed."""
        _, _, receiving_marker = _run_main(tmp_path, packets=[_VITA49_PKT])
        assert receiving_marker.exists(), "RECEIVING_MARKER not written after first packet"

    def test_absent_with_no_packets(self, tmp_path):
        """With no packets RECEIVING_MARKER must NOT be written -- PREPASS may be
        before AOS, so 'bound but no packets yet' is the expected normal state."""
        _, _, receiving_marker = _run_main(tmp_path, packets=[])
        assert not receiving_marker.exists(), (
            "RECEIVING_MARKER must not exist when no packets arrived"
        )

    def test_written_only_once_for_multiple_packets(self, tmp_path):
        """Sending two packets must not raise -- RECEIVING_MARKER is touched once."""
        _, _, receiving_marker = _run_main(
            tmp_path, packets=[_VITA49_PKT, _VITA49_PKT]
        )
        assert receiving_marker.exists()


# ---------------------------------------------------------------------------
# Task 9.2 â€” --raw-tee dual output
# ---------------------------------------------------------------------------


class TestRawTee:
    """--raw-tee writes raw payloads to the tee path AND parsed frames to main output."""

    def test_tee_file_contains_raw_packet(self, tmp_path):
        """The tee file must contain the exact raw packet bytes."""
        tee_path = tmp_path / "raw.bin"
        _run_main(
            tmp_path,
            extra_args=["--raw-tee", str(tee_path)],
            packets=[_VITA49_PKT],
        )
        assert tee_path.exists(), "--raw-tee file was not created"
        assert tee_path.read_bytes() == _VITA49_PKT, (
            "Tee file content must equal the original raw packet"
        )

    def test_main_output_still_has_parsed_frame(self, tmp_path):
        """Main output must contain the VITA-49 frame payload even when --raw-tee is set.
        Removing --raw-tee support would still leave the parsed output, but removing
        the tee write would cause test_tee_file_contains_raw_packet to fail.
        This test confirms --raw-tee does NOT suppress the parsed output."""
        tee_path = tmp_path / "raw.bin"
        output_path, _, _ = _run_main(
            tmp_path,
            extra_args=["--raw-tee", str(tee_path)],
            packets=[_VITA49_PKT],
        )
        assert output_path.read_bytes() == _FRAME_PAYLOAD, (
            "--raw-tee must not suppress the parsed frame output"
        )

    def test_tee_captures_non_signal_packets_excluded_from_parsed_output(self, tmp_path):
        """Non-Signal-Data packets (e.g. Context type=4) must appear in the raw tee
        but must NOT appear in the parsed output (extract_frame_payload returns None)."""
        tee_path = tmp_path / "raw.bin"
        output_path, _, _ = _run_main(
            tmp_path,
            extra_args=["--raw-tee", str(tee_path)],
            packets=[_VITA49_PKT, _NON_SIGNAL_PKT],
        )
        # Raw tee gets both packets concatenated
        assert tee_path.read_bytes() == _VITA49_PKT + _NON_SIGNAL_PKT
        # Parsed output gets only the frame from the valid Signal Data packet
        assert output_path.read_bytes() == _FRAME_PAYLOAD

    def test_no_tee_file_without_flag(self, tmp_path):
        """Without --raw-tee no extra file is written; parsed output is unaffected."""
        unexpected_tee = tmp_path / "raw.bin"
        output_path, _, _ = _run_main(tmp_path, packets=[_VITA49_PKT])
        assert not unexpected_tee.exists(), "No tee file should be created without --raw-tee"
        assert output_path.read_bytes() == _FRAME_PAYLOAD

    def test_tee_is_empty_with_no_packets(self, tmp_path):
        """When --raw-tee is given but no packets arrive the tee file exists but is empty."""
        tee_path = tmp_path / "raw.bin"
        _run_main(tmp_path, extra_args=["--raw-tee", str(tee_path)], packets=[])
        assert tee_path.exists(), "--raw-tee file must be created even with no packets"
        assert tee_path.read_bytes() == b"", "Tee file must be empty when no packets arrived"



# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Python 3.9 compatibility tests
# ---------------------------------------------------------------------------
LISTENER_SOURCE = Path(__file__).parent.parent / "scripts" / "sync_receiver_listen.py"


def _has_future_annotations(tree: ast.Module) -> bool:
    return any(
        isinstance(n, ast.ImportFrom)
        and n.module == "__future__"
        and any(a.name == "annotations" for a in n.names)
        for n in tree.body
    )


def _runtime_pep604_annotations(source: str) -> list:
    """Line numbers of `X | Y` annotations that Python 3.9 would evaluate.

    PEP 604 unions in annotations only fail on 3.9 when annotations are
    evaluated at definition time, i.e. WITHOUT `from __future__ import
    annotations`. Only annotation nodes are inspected (AnnAssign, arg,
    function returns); bitwise `|` elsewhere is legitimate on 3.9.
    """
    tree = ast.parse(source)
    if _has_future_annotations(tree):
        return []
    bad = []
    for node in ast.walk(tree):
        annotations = []
        if isinstance(node, ast.AnnAssign):
            annotations.append(node.annotation)
        elif isinstance(node, ast.arg) and node.annotation is not None:
            annotations.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
            annotations.append(node.returns)
        for ann in annotations:
            bad.extend(
                n.lineno
                for n in ast.walk(ann)
                if isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr)
            )
    return bad


class TestPython39Compatibility:
    """The listener runs on AL2023 Python 3.9, where `-> bytes | None` raises
    TypeError at import unless `from __future__ import annotations` is present."""

    def test_from_future_annotations_present(self):
        assert "from __future__ import annotations" in LISTENER_SOURCE.read_text()

    def test_listener_has_no_runtime_evaluated_pep604_annotations(self):
        assert _runtime_pep604_annotations(LISTENER_SOURCE.read_text()) == []

    def test_checker_flags_return_union_without_future_import(self):
        src = "def f() -> bytes | None:\n    return None\n"
        assert _runtime_pep604_annotations(src) == [1]

    def test_checker_flags_arg_and_annassign_unions_without_future_import(self):
        src = "def f(x: int | str) -> int:\n    y: bytes | None = None\n    return 1\n"
        assert sorted(_runtime_pep604_annotations(src)) == [1, 2]

    def test_checker_accepts_union_with_future_import(self):
        src = "from __future__ import annotations\n\ndef f() -> bytes | None:\n    return None\n"
        assert _runtime_pep604_annotations(src) == []

    def test_checker_ignores_bitwise_or_outside_annotations(self):
        src = "FLAGS = 1 | 2\nS = {1} | {2}\n\ndef f(a: int) -> int:\n    return a | 1\n"
        assert _runtime_pep604_annotations(src) == []

    def test_checker_agrees_with_real_python_behaviour(self):
        """On interpreters < 3.10 the flagged source really fails at import."""
        if sys.version_info >= (3, 10):
            pytest.skip("PEP 604 evaluation only fails on Python < 3.10")
        with pytest.raises(TypeError):
            exec("def f() -> bytes | None:\n    return None\n", {})


# ---------------------------------------------------------------------------
# Task 1.1 -- VITA-49 header parser derived from the flag bits
# ---------------------------------------------------------------------------

from hypothesis import given, settings, strategies as st  # noqa: E402


def _build(pkt_type, c, t, tsi, tsf, payload, *, size_override=None, pad=b""):
    """Build a datagram for the given flags; independent of header_words_for.

    Header words are counted here by hand: header word, +1 stream id for
    types 1/3, +2 class id, +1 TSI word, +2 TSF words.
    """
    n_hdr = 1
    if pkt_type in (1, 3):
        n_hdr += 1
    if c:
        n_hdr += 2
    if tsi:
        n_hdr += 1
    if tsf:
        n_hdr += 2
    assert len(payload) % 4 == 0
    size_words = n_hdr + len(payload) // 4 + (1 if t else 0)
    if size_override is not None:
        size_words = size_override
    word0 = (
        (pkt_type << 28) | (c << 27) | (t << 26) | (tsi << 22) | (tsf << 20) | size_words
    )
    body = b"\x11" * ((n_hdr - 1) * 4) + payload + (b"\x22\x22\x22\x22" if t else b"")
    return word0.to_bytes(4, "big") + body + pad


class TestHeaderParser:
    @settings(max_examples=200, deadline=None)
    @given(
        pkt_type=st.integers(0, 3),
        c=st.integers(0, 1),
        t=st.integers(0, 1),
        tsi=st.integers(0, 3),
        tsf=st.integers(0, 3),
        words=st.integers(1, 40),
        seed=st.binary(min_size=4, max_size=4),
    )
    def test_payload_recovered_for_any_flag_combination(
        self, pkt_type, c, t, tsi, tsf, words, seed
    ):
        payload = (seed * words)[: words * 4]
        res = listener_mod.parse_packet(_build(pkt_type, c, t, tsi, tsf, payload))
        assert res.kind == "frame"
        assert res.payload == payload
        assert res.key == (pkt_type, c, t, tsi, tsf)

    @pytest.mark.parametrize(
        "pkt_type,c,t,tsi,tsf,offset",
        [
            (1, 1, 0, 1, 1, 28),  # the old fixed 7-word case
            (1, 0, 0, 1, 1, 20),  # no class id
            (0, 0, 0, 0, 0, 4),  # bare header, no stream id
            (3, 1, 0, 0, 0, 16),  # stream id + class id
            (2, 0, 0, 3, 3, 16),  # TSI word + TSF words, no stream id
        ],
    )
    def test_pinned_payload_offsets(self, pkt_type, c, t, tsi, tsf, offset):
        payload = b"\xCA\xFE\xBA\xBE\x01\x02\x03\x04"
        pkt = _build(pkt_type, c, t, tsi, tsf, payload)
        assert pkt[offset : offset + len(payload)] == payload  # test-builder sanity
        res = listener_mod.parse_packet(pkt)
        assert res.kind == "frame"
        assert res.payload == payload

    def test_pinned_28_byte_case_unchanged(self):
        res = listener_mod.parse_packet(_VITA49_PKT)
        assert res.kind == "frame"
        assert res.payload == _FRAME_PAYLOAD

    def test_no_class_id_variant_is_not_cut_at_offset_28(self):
        """Old parser sliced at byte 28 regardless of flags; here the payload
        starts at byte 20, so the 8 bytes before offset 28 must be included."""
        payload = bytes(range(1, 17))
        pkt = _build(1, 0, 0, 1, 1, payload)
        assert listener_mod.extract_frame_payload(pkt) == payload

    def test_trailer_is_excluded_from_payload(self):
        payload = b"\x01\x02\x03\x04"
        res = listener_mod.parse_packet(_build(1, 1, 1, 1, 1, payload))
        assert res.payload == payload

    def test_context_packets_counted_not_written(self):
        res = listener_mod.parse_packet(_NON_SIGNAL_PKT)
        assert res.kind == "context"
        assert res.payload is None
        c = listener_mod.Counters()
        c.record(_NON_SIGNAL_PKT, res)
        assert c.context == 1 and c.frames == 0 and c.bytes_written == 0

    def test_unsupported_type(self):
        pkt = (0x9 << 28 | 2).to_bytes(4, "big") + b"\x00" * 4
        assert listener_mod.parse_packet(pkt).kind == "unsupported"

    def test_data_types_option_restricts_types(self):
        pkt = _build(0, 0, 0, 0, 0, b"\x01\x02\x03\x04")
        assert listener_mod.parse_packet(pkt, (0, 1, 2, 3)).kind == "frame"
        assert listener_mod.parse_packet(pkt, (1,)).kind == "unsupported"

    def test_truncated(self):
        pkt = _build(1, 1, 0, 1, 1, b"\x01\x02\x03\x04" * 4)
        assert listener_mod.parse_packet(pkt[:-4]).kind == "truncated"

    def test_malformed_size_smaller_than_header(self):
        pkt = _build(1, 1, 0, 1, 1, b"\x01\x02\x03\x04", size_override=3)
        assert listener_mod.parse_packet(pkt).kind == "malformed"

    def test_malformed_datagram_shorter_than_one_word(self):
        assert listener_mod.parse_packet(b"\x10\x00").kind == "malformed"

    def test_empty_payload(self):
        pkt = _build(1, 1, 0, 1, 1, b"")
        assert listener_mod.parse_packet(pkt).kind == "empty"

    def test_padded_is_accepted_and_counted(self):
        payload = b"\xAA\xBB\xCC\xDD"
        pkt = _build(1, 1, 0, 1, 1, payload, pad=b"\x00" * 8)
        res = listener_mod.parse_packet(pkt)
        assert res.kind == "frame" and res.payload == payload and res.padded
        c = listener_mod.Counters()
        c.record(pkt, res)
        assert c.padded == 1 and c.frames == 1

    def test_counters_per_reason_and_header_stats(self):
        c = listener_mod.Counters()
        pkts = [
            _VITA49_PKT,
            _VITA49_PKT,
            _NON_SIGNAL_PKT,
            _build(1, 1, 0, 1, 1, b"")[:],  # empty
            _build(1, 1, 0, 1, 1, b"\x01\x02\x03\x04")[:-4],  # truncated
            _build(1, 1, 0, 1, 1, b"\x01\x02\x03\x04", size_override=3),  # malformed
            (0xA << 28 | 2).to_bytes(4, "big") + b"\x00" * 4,  # unsupported
        ]
        for p in pkts:
            c.record(p, listener_mod.parse_packet(p))
        d = c.to_dict()
        assert d["packets"] == 7
        assert d["frames"] == 2
        assert d["context"] == 1
        assert d["drops"] == {"unsupported": 1, "malformed": 1, "empty": 1, "truncated": 1}
        assert d["header_stats"]["type=1,C=1,T=0,TSI=1,TSF=1"] == 5
        assert d["header_stats"]["type=4,C=0,T=0,TSI=0,TSF=0"] == 1

    def test_raw_tee_receives_every_datagram_even_dropped_ones(self, tmp_path):
        tee = tmp_path / "raw.bin"
        junk = b"\x10\x00"  # malformed
        _run_main(tmp_path, extra_args=["--raw-tee", str(tee)], packets=[junk, _VITA49_PKT])
        assert tee.read_bytes() == junk + _VITA49_PKT

    def test_main_parses_no_class_id_stream(self, tmp_path):
        payload = bytes(range(1, 17))
        out, _, _ = _run_main(tmp_path, packets=[_build(1, 0, 0, 1, 1, payload)])
        assert out.read_bytes() == payload


# ---------------------------------------------------------------------------
# Task 1.2 -- service mode
# ---------------------------------------------------------------------------

import json  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402


def _free_port():
    """A UDP port that is free on 127.0.0.1 (explicit loopback: WinError 10049)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("condition not met within %.1fs" % timeout)


def _read_status(status_dir):
    path = Path(status_dir) / "status.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except ValueError:
        return None
    except PermissionError:
        # Windows only: the service replaces status.json every status_interval
        # (os.replace); opening the file during that instant raises
        # PermissionError (WinError 5, no FILE_SHARE_DELETE handshake). The file
        # is not stale or held by another test; treat as "not readable now" and
        # let _wait_for poll again. The service symmetrically retries its own
        # failed replace on the next tick (status_write_error warning).
        return None


def test_read_status_tolerates_windows_replace_race(tmp_path):
    """Regression for the flaky PermissionError: status.json is replaced every
    status_interval and a read racing the os.replace raises PermissionError on
    Windows. The helper must report 'not readable now', not raise."""
    (tmp_path / "status.json").write_text('{"ok": 1}')
    assert _read_status(tmp_path) == {"ok": 1}
    with patch.object(Path, "read_text", side_effect=PermissionError(13, "denied")):
        assert _read_status(tmp_path) is None


class _Service:
    """A real ServiceRunner on 127.0.0.1 driven in a thread."""

    def __init__(self, tmp_path, **listener_kwargs):
        self.port = _free_port()
        self.status_dir = tmp_path / "run"
        self.spool = tmp_path / "spool"
        kwargs = dict(status_interval=0.05)
        kwargs.update(listener_kwargs)
        self.listener = listener_mod.ServiceListener(
            "127.0.0.1", self.port, self.spool, self.status_dir, **kwargs
        )
        self.runner = listener_mod.ServiceRunner(self.listener, recv_timeout=0.05)
        assert self.runner.open_socket()
        self.thread = threading.Thread(target=self.runner.serve, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def send(self, data):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))  # explicit loopback: WinError 10049 on multi-NIC Windows
        s.sendto(data, ("127.0.0.1", self.port))
        s.close()

    def stop(self):
        self.runner.request_stop()
        self.thread.join(timeout=5)
        assert not self.thread.is_alive()


class TestServiceBindPolicy:
    @pytest.mark.parametrize("bind", ["0.0.0.0", "", "::"])
    def test_wildcard_bind_refused(self, bind):
        assert listener_mod.validate_service_bind(bind, 50000)

    def test_wan_port_refused(self):
        assert listener_mod.validate_service_bind("127.0.0.1", 55888)

    def test_loopback_lan_port_accepted(self):
        assert listener_mod.validate_service_bind("127.0.0.1", 50000) is None

    def test_cli_refuses_wildcard_without_binding(self, tmp_path):
        argv = ["x", "--service", "--bind", "0.0.0.0", "--port", "50000",
                "--spool", str(tmp_path / "s"), "--status-dir", str(tmp_path / "r")]
        with patch.object(sys, "argv", argv), patch("socket.socket") as sock:
            with pytest.raises(SystemExit) as exc:
                listener_mod.main()
        assert exc.value.code == 2
        sock.assert_not_called()

    def test_cli_refuses_wan_port(self, tmp_path):
        argv = ["x", "--service", "--bind", "127.0.0.1", "--port", "55888",
                "--spool", str(tmp_path / "s"), "--status-dir", str(tmp_path / "r")]
        with patch.object(sys, "argv", argv), patch("socket.socket") as sock:
            with pytest.raises(SystemExit) as exc:
                listener_mod.main()
        assert exc.value.code == 2
        sock.assert_not_called()


class TestServiceRunner:
    def test_bind_failure_reports_not_ready(self, tmp_path):
        blocker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        blocker.bind(("127.0.0.1", 0))
        port = blocker.getsockname()[1]
        try:
            argv = ["x", "--service", "--bind", "127.0.0.1", "--port", str(port),
                    "--spool", str(tmp_path / "s"), "--status-dir", str(tmp_path / "r")]
            with patch.object(sys, "argv", argv):
                with pytest.raises(SystemExit) as exc:
                    listener_mod.main()
        finally:
            blocker.close()
        assert exc.value.code == 1
        status = _read_status(tmp_path / "r")
        assert status["bound"] is False
        assert status["bind"] == "127.0.0.1:%d" % port

    def test_status_fields_after_bind(self, tmp_path):
        svc = _Service(tmp_path).start()
        try:
            status = _wait_for(lambda: _read_status(svc.status_dir))
        finally:
            svc.stop()
        for key in ("bound", "bind", "rcvbuf", "started_at", "heartbeat", "contact_id",
                    "contact_source", "segment", "counters", "header_stats"):
            assert key in status, key
        assert status["bound"] is True
        assert status["bind"] == "127.0.0.1:%d" % svc.port
        assert status["rcvbuf"] > 0
        assert status["contact_source"] == "none"
        assert set(status["counters"]["drops"]) == {
            "unsupported", "malformed", "empty", "truncated"
        }

    def test_granted_rcvbuf_is_logged(self, tmp_path, caplog):
        with caplog.at_level("INFO", logger="sync_receiver_listen"):
            svc = _Service(tmp_path)
        svc.runner.sock.close()
        lines = [json.loads(r.getMessage()) for r in caplog.records
                 if '"listener_bound"' in r.getMessage()]
        assert len(lines) == 1
        assert lines[0]["rcvbuf_requested"] == 16 * 1024 * 1024
        assert lines[0]["rcvbuf_granted"] == svc.listener.rcvbuf > 0

    def test_heartbeat_advances(self, tmp_path):
        svc = _Service(tmp_path).start()
        try:
            first = _wait_for(lambda: _read_status(svc.status_dir))["heartbeat"]
            _wait_for(lambda: _read_status(svc.status_dir)["heartbeat"] > first)
        finally:
            svc.stop()

    def test_counters_follow_real_datagrams(self, tmp_path):
        svc = _Service(tmp_path).start()
        try:
            svc.send(_VITA49_PKT)
            svc.send(_NON_SIGNAL_PKT)
            svc.send(b"\x10\x00")
            status = _wait_for(
                lambda: (s := _read_status(svc.status_dir)) and s["counters"]["packets"] == 3 and s
            )
        finally:
            svc.stop()
        c = status["counters"]
        assert (c["frames"], c["context"], c["drops"]["malformed"]) == (1, 1, 1)
        assert status["header_stats"]["type=1,C=1,T=0,TSI=1,TSF=1"] == 1

    def test_stop_marks_unbound(self, tmp_path):
        svc = _Service(tmp_path).start()
        _wait_for(lambda: _read_status(svc.status_dir))
        svc.stop()
        assert _read_status(svc.status_dir)["bound"] is False


class TestServicePython39:
    def test_script_parses_with_python39_grammar(self):
        ast.parse(LISTENER_SOURCE.read_text(), feature_version=(3, 9))


# ---------------------------------------------------------------------------
# Task 1.3 -- contact following, segments, prune
# ---------------------------------------------------------------------------

import argparse  # noqa: E402
import os  # noqa: E402
from http.server import BaseHTTPRequestHandler, HTTPServer  # noqa: E402


class _FakeImds:
    """Minimal IMDSv2: PUT token, GET tag with token header (401 without)."""

    TOKEN = "tok-123"

    def __init__(self):
        self.tag = None  # None -> 404
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_PUT(self):
                outer.requests.append(("PUT", self.path, {k.lower(): v for k, v in self.headers.items()}))
                if self.path != "/latest/api/token":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(outer.TOKEN.encode())

            def do_GET(self):
                outer.requests.append(("GET", self.path, {k.lower(): v for k, v in self.headers.items()}))
                if self.headers.get("X-aws-ec2-metadata-token") != outer.TOKEN:
                    self.send_error(401)
                    return
                if self.path != "/latest/meta-data/tags/instance/SyncContactId" or outer.tag is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(outer.tag.encode())

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def imds():
    fake = _FakeImds()
    yield fake
    try:
        fake.close()
    except Exception:
        pass


def _pkt(n):
    """A distinct valid 7-word packet per n."""
    payload = n.to_bytes(4, "big")
    return _build(1, 1, 0, 1, 1, payload)


def _listener(tmp_path, imds_fake, **kw):
    params = dict(
        imds=listener_mod.ImdsClient(imds_fake.url, timeout=1.0),
        tag_interval=0.0,
        status_interval=0.0,
        meta_interval=0.0,
    )
    params.update(kw)
    return listener_mod.ServiceListener(
        "127.0.0.1", 50000, tmp_path / "spool", tmp_path / "run", **params
    )


class TestImdsClient:
    def test_reads_tag_with_imdsv2_token(self, imds):
        imds.tag = "dryrun-0001"
        assert listener_mod.ImdsClient(imds.url).get_tag() == ("ok", "dryrun-0001")
        put = [r for r in imds.requests if r[0] == "PUT"][0]
        assert put[2].get("x-aws-ec2-metadata-token-ttl-seconds") == "60"
        get = [r for r in imds.requests if r[0] == "GET"][0]
        assert get[2]["x-aws-ec2-metadata-token"] == imds.TOKEN

    def test_absent_tag_is_404(self, imds):
        assert listener_mod.ImdsClient(imds.url).get_tag() == ("absent", None)

    def test_unreachable_is_error(self):
        port = _free_port()
        assert listener_mod.ImdsClient("http://127.0.0.1:%d" % port, timeout=0.5).get_tag() == (
            "error",
            None,
        )

    @pytest.mark.parametrize(
        "value,ok",
        [
            ("ccc4fe43-eb79-4ac3-9ebe-80d44330908a", True),
            ("dryrun-0001", True),
            ("a" * 64, True),
            ("a" * 65, False),
            ("", False),
            ("bad id", False),
            ("../etc", False),
            ("abc\n", False),
            ("ünï", False),
        ],
    )
    def test_contact_id_regex(self, value, ok):
        assert listener_mod.valid_contact_id(value) is ok


class TestSegments:
    def test_files_created_lazily(self, tmp_path, imds):
        imds.tag = "c-1"
        L = _listener(tmp_path, imds)
        L.tick()
        assert not (tmp_path / "spool").exists(), "nothing on disk before the first datagram"
        L.on_datagram(_pkt(1))
        seg = tmp_path / "spool" / "c-1"
        assert {p.name for p in seg.iterdir()} == {"combined.cadu", "raw_capture.bin", "segment.json"}
        meta = json.loads((seg / "segment.json").read_text())
        assert meta["contact_id"] == "c-1" and meta["contact_source"] == "tag"
        assert meta["closed_at"] is None
        L.shutdown()
        assert (seg / "raw_capture.bin").read_bytes() == _pkt(1)
        assert (seg / "combined.cadu").read_bytes() == (1).to_bytes(4, "big")

    def test_tag_switch_loses_no_datagram(self, tmp_path, imds):
        imds.tag = "c-A"
        L = _listener(tmp_path, imds)
        L.tick()
        for n in (1, 2, 3):
            L.on_datagram(_pkt(n))
        imds.tag = "c-B"
        L.tick()  # polls the tag, closes A
        for n in (4, 5):
            L.on_datagram(_pkt(n))
        L.shutdown()
        spool = tmp_path / "spool"
        assert (spool / "c-A" / "raw_capture.bin").read_bytes() == b"".join(_pkt(n) for n in (1, 2, 3))
        assert (spool / "c-B" / "raw_capture.bin").read_bytes() == b"".join(_pkt(n) for n in (4, 5))
        a = json.loads((spool / "c-A" / "segment.json").read_text())
        b = json.loads((spool / "c-B" / "segment.json").read_text())
        assert (a["packets"], b["packets"]) == (3, 2)
        assert a["closed_at"] is not None and (spool / "c-A" / ".closed").exists()
        assert (spool / "c-B" / ".closed").exists()  # closed by shutdown
        assert L.counters.packets == 5

    @pytest.mark.parametrize("tag", [None, "bad id!", "a" * 65, "../x"])
    def test_unassigned_when_tag_absent_or_invalid(self, tmp_path, imds, tag):
        imds.tag = tag
        L = _listener(tmp_path, imds)
        L.tick()
        L.on_datagram(_pkt(1))
        L.shutdown()
        dirs = [p for p in (tmp_path / "spool").iterdir()]
        assert len(dirs) == 1 and dirs[0].name.startswith("unassigned-")
        assert (tmp_path / "spool" / "x").exists() is False
        meta = json.loads((dirs[0] / "segment.json").read_text())
        assert meta["contact_id"] is None and meta["contact_source"] == "none"

    def test_uploaded_id_is_refused(self, tmp_path, imds):
        done = tmp_path / "spool" / "c-done"
        done.mkdir(parents=True)
        (done / ".uploaded").touch()
        imds.tag = "c-done"
        L = _listener(tmp_path, imds)
        L.tick()
        L.on_datagram(_pkt(1))
        st = L.status()
        L.shutdown()
        assert {p.name for p in done.iterdir()} == {".uploaded"}, "uploaded segment must stay untouched"
        names = [p.name for p in (tmp_path / "spool").iterdir() if p.name != "c-done"]
        assert len(names) == 1 and names[0].startswith("unassigned-")
        assert st["contact_source"] == "uploaded" and st["contact_id"] is None

    def test_tag_becoming_uploaded_mid_segment_switches(self, tmp_path, imds):
        imds.tag = "c-up"
        L = _listener(tmp_path, imds)
        L.tick()
        L.on_datagram(_pkt(1))
        (tmp_path / "spool" / "c-up" / ".uploaded").touch()
        L.tick()
        L.on_datagram(_pkt(2))
        L.shutdown()
        assert (tmp_path / "spool" / "c-up" / "raw_capture.bin").read_bytes() == _pkt(1)

    def test_closed_segment_is_reopened_and_counters_continue(self, tmp_path, imds):
        imds.tag = "c-r"
        L = _listener(tmp_path, imds)
        L.tick()
        L.on_datagram(_pkt(1))
        L.on_datagram(_pkt(2))
        assert L.close_segment() is not None
        assert (tmp_path / "spool" / "c-r" / ".closed").exists()
        L.on_datagram(_pkt(3))
        L.shutdown()
        seg = tmp_path / "spool" / "c-r"
        assert seg.joinpath("raw_capture.bin").read_bytes() == b"".join(_pkt(n) for n in (1, 2, 3))
        assert json.loads(seg.joinpath("segment.json").read_text())["packets"] == 3

    def test_imds_error_keeps_last_known_tag(self, tmp_path, imds):
        imds.tag = "c-k"
        L = _listener(tmp_path, imds)
        L.tick()
        L.on_datagram(_pkt(1))
        imds.close()
        L.tick()  # IMDS now unreachable
        L.on_datagram(_pkt(2))
        L.shutdown()
        assert (tmp_path / "spool" / "c-k" / "raw_capture.bin").read_bytes() == _pkt(1) + _pkt(2)

    def test_segment_json_rewritten_while_open(self, tmp_path, imds):
        imds.tag = "c-m"
        clock = {"t": 1000.0}
        L = _listener(tmp_path, imds, mono=lambda: clock["t"], meta_interval=30.0,
                      tag_interval=1e9, status_interval=1e9)
        L.tick()
        L.on_datagram(_pkt(1))
        L.on_datagram(_pkt(2))
        meta = tmp_path / "spool" / "c-m" / "segment.json"
        assert json.loads(meta.read_text())["packets"] == 0  # only the open-time write
        clock["t"] += 29.0
        L.tick()
        assert json.loads(meta.read_text())["packets"] == 0, "not rewritten before 30 s"
        clock["t"] += 2.0
        L.tick()
        data = json.loads(meta.read_text())
        assert data["packets"] == 2 and data["closed_at"] is None
        L.shutdown()

    def test_status_reports_tag_and_segment(self, tmp_path, imds):
        imds.tag = "c-s"
        L = _listener(tmp_path, imds)
        L.tick()
        assert (L.status()["contact_id"], L.status()["contact_source"], L.status()["segment"]) == (
            "c-s", "tag", None)
        L.on_datagram(_pkt(1))
        assert L.status()["segment"] == "c-s"
        L.shutdown()


class TestSpoolPrune:
    def _seg(self, root, name, age_days, now):
        d = root / name
        d.mkdir(parents=True)
        f = d / "raw_capture.bin"
        f.write_bytes(b"x")
        t = now - age_days * 86400
        os.utime(str(f), (t, t))
        os.utime(str(d), (t, t))
        return d

    def test_prunes_only_segments_older_than_14_days(self, tmp_path):
        now = time.time()
        spool = tmp_path / "spool"
        self._seg(spool, "old", 15, now)
        self._seg(spool, "fresh", 13, now)
        mixed = self._seg(spool, "mixed", 20, now)
        (mixed / "segment.json").write_text("{}")  # recent file keeps the segment
        pruned = listener_mod.prune_spool(spool, now)
        assert pruned == ["old"]
        assert sorted(p.name for p in spool.iterdir()) == ["fresh", "mixed"]

    def test_missing_spool_is_fine(self, tmp_path):
        assert listener_mod.prune_spool(tmp_path / "nope", time.time()) == []

    def test_run_service_prunes_at_startup_and_wires_imds(self, tmp_path, imds, monkeypatch):
        now = time.time()
        spool = tmp_path / "spool"
        self._seg(spool, "ancient", 30, now)
        seen = {}

        def fake_serve(self):
            seen["listener"] = self.listener
            self.sock.close()

        monkeypatch.setattr(listener_mod.ServiceRunner, "serve", fake_serve)
        args = argparse.Namespace(
            bind="127.0.0.1", port=_free_port(), spool=str(spool),
            status_dir=str(tmp_path / "run"), data_types="0,1,2,3", imds_base=imds.url,
        )
        assert listener_mod.run_service(args, install_signals=False) == 0
        assert not (spool / "ancient").exists()
        assert seen["listener"].imds.base_url == imds.url


class TestServiceFollowsTagEndToEnd:
    def test_real_socket_switches_segment_on_tag_change(self, tmp_path, imds):
        imds.tag = "dryrun-0001"
        svc = _Service(
            tmp_path,
            imds=listener_mod.ImdsClient(imds.url),
            tag_interval=0.05,
            meta_interval=0.05,
        ).start()
        try:
            svc.send(_pkt(1))
            _wait_for(lambda: (_read_status(svc.status_dir) or {}).get("segment") == "dryrun-0001")
            imds.tag = "dryrun-0002"
            _wait_for(lambda: (_read_status(svc.status_dir) or {}).get("contact_id") == "dryrun-0002")
            svc.send(_pkt(2))
            _wait_for(lambda: (_read_status(svc.status_dir) or {}).get("segment") == "dryrun-0002")
        finally:
            svc.stop()
        spool = svc.spool
        assert (spool / "dryrun-0001" / "raw_capture.bin").read_bytes() == _pkt(1)
        assert (spool / "dryrun-0002" / "raw_capture.bin").read_bytes() == _pkt(2)


# ---------------------------------------------------------------------------
# Task 1.4 -- SIGUSR1 rotation and SIGTERM flush
# ---------------------------------------------------------------------------

import signal  # noqa: E402
import subprocess  # noqa: E402

_POSIX_SIGNALS = hasattr(signal, "SIGUSR1") and sys.platform != "win32"


class TestRotation:
    def test_rotate_closes_segment_and_records_it(self, tmp_path, imds):
        imds.tag = "c-rot"
        L = _listener(tmp_path, imds)
        L.tick()
        for n in (1, 2, 3):
            L.on_datagram(_pkt(n))
        record = L.rotate()
        seg = tmp_path / "spool" / "c-rot"
        assert (seg / ".closed").exists()
        assert L.segment is None, "listener goes idle after rotation"
        on_disk = json.loads((tmp_path / "run" / "last_rotation.json").read_text())
        assert on_disk == record
        assert set(on_disk) == {"segment", "closed_at", "packets", "bytes"}
        assert on_disk["segment"] == "c-rot" and on_disk["packets"] == 3
        assert on_disk["bytes"] == 3 * len(_pkt(1))
        assert seg.joinpath("raw_capture.bin").read_bytes() == b"".join(_pkt(n) for n in (1, 2, 3))

    def test_rotate_when_idle_writes_null_segment(self, tmp_path, imds):
        L = _listener(tmp_path, imds)
        record = L.rotate()
        assert record["segment"] is None and record["packets"] == 0 and record["bytes"] == 0
        assert (tmp_path / "run" / "last_rotation.json").exists()
        assert not (tmp_path / "spool").exists()

    def test_after_rotation_uploaded_id_goes_to_unassigned(self, tmp_path, imds):
        imds.tag = "c-after"
        L = _listener(tmp_path, imds)
        L.tick()
        L.on_datagram(_pkt(1))
        L.rotate()
        (tmp_path / "spool" / "c-after" / ".uploaded").touch()  # what finish does
        L.on_datagram(_pkt(2))
        L.shutdown()
        assert (tmp_path / "spool" / "c-after" / "raw_capture.bin").read_bytes() == _pkt(1)
        assert any(p.name.startswith("unassigned-") for p in (tmp_path / "spool").iterdir())

    def test_after_rotation_not_uploaded_id_reopens_same_segment(self, tmp_path, imds):
        imds.tag = "c-again"
        L = _listener(tmp_path, imds)
        L.tick()
        L.on_datagram(_pkt(1))
        L.rotate()
        L.on_datagram(_pkt(2))
        L.shutdown()
        raw = (tmp_path / "spool" / "c-again" / "raw_capture.bin").read_bytes()
        assert raw == _pkt(1) + _pkt(2)

    def test_runner_rotates_on_request(self, tmp_path):
        svc = _Service(tmp_path).start()
        try:
            svc.send(_pkt(1))
            _wait_for(lambda: (_read_status(svc.status_dir) or {}).get("segment"))
            rot = svc.status_dir / "last_rotation.json"
            svc.runner.request_rotate()
            record = _wait_for(lambda: rot.exists() and json.loads(rot.read_text()))
            assert record["segment"].startswith("unassigned-") and record["packets"] == 1
            _wait_for(lambda: (_read_status(svc.status_dir) or {}).get("segment") is None)
        finally:
            svc.stop()


class TestShutdownFlush:
    def test_stop_flushes_and_closes_open_segment(self, tmp_path):
        svc = _Service(tmp_path, meta_interval=1e9).start()
        try:
            for n in range(1, 4):
                svc.send(_pkt(n))
            _wait_for(lambda: svc.listener.counters.packets == 3)
        finally:
            svc.stop()
        segs = list(svc.spool.iterdir())
        assert len(segs) == 1
        seg = segs[0]
        assert (seg / ".closed").exists()
        meta = json.loads((seg / "segment.json").read_text())
        assert meta["packets"] == 3 and meta["closed_at"] is not None
        assert (seg / "raw_capture.bin").stat().st_size == 3 * len(_pkt(1))
        assert (seg / "combined.cadu").stat().st_size == 12


def _start_service_process(tmp_path, imds_url):
    port = _free_port()
    script = Path(__file__).parent.parent / "scripts" / "sync_receiver_listen.py"
    proc = subprocess.Popen(
        [sys.executable, str(script), "--service", "--bind", "127.0.0.1", "--port", str(port),
         "--spool", str(tmp_path / "spool"), "--status-dir", str(tmp_path / "run"),
         "--imds-base", imds_url],
        stderr=subprocess.PIPE,
    )
    status_file = tmp_path / "run" / "status.json"
    try:
        _wait_for(lambda: status_file.exists() and (_read_status(tmp_path / "run") or {}).get("bound"), 15)
    except AssertionError:
        proc.kill()
        raise AssertionError("service not bound: " + proc.communicate()[1].decode(errors="replace"))
    return proc, port


@pytest.mark.skipif(not _POSIX_SIGNALS, reason="needs POSIX signals (SIGUSR1)")
class TestRealSignals:
    @staticmethod
    def _wait_tag(proc, tmp_path, cid):
        try:
            _wait_for(lambda: (_read_status(tmp_path / "run") or {}).get("contact_id") == cid)
        except AssertionError:
            proc.kill()
            raise AssertionError(
                "tag not followed: %s %s"
                % (_read_status(tmp_path / "run"), proc.communicate()[1].decode(errors="replace"))
            )

    def _send(self, port, data):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))  # explicit loopback: WinError 10049 on multi-NIC Windows
        s.sendto(data, ("127.0.0.1", port))
        s.close()

    def test_sigusr1_rotates_a_real_process(self, tmp_path, imds):
        imds.tag = "c-sig"
        proc, port = _start_service_process(tmp_path, imds.url)
        try:
            self._wait_tag(proc, tmp_path, "c-sig")
            self._send(port, _pkt(1))
            self._send(port, _pkt(2))
            _wait_for(lambda: (_read_status(tmp_path / "run") or {}).get("counters", {}).get("packets") == 2, 15)  # status is written every 5 s
            proc.send_signal(signal.SIGUSR1)
            rot = tmp_path / "run" / "last_rotation.json"
            record = _wait_for(lambda: rot.exists() and json.loads(rot.read_text()), 10)
            assert record["segment"] == "c-sig" and record["packets"] == 2
            assert (tmp_path / "spool" / "c-sig" / ".closed").exists()
            assert proc.poll() is None, "rotation must not stop the service"
        finally:
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=10)

    def test_sigterm_flushes_and_closes_before_exit(self, tmp_path, imds):
        imds.tag = "c-term"
        proc, port = _start_service_process(tmp_path, imds.url)
        try:
            self._wait_tag(proc, tmp_path, "c-term")
            for n in (1, 2, 3):
                self._send(port, _pkt(n))
            _wait_for(lambda: (_read_status(tmp_path / "run") or {}).get("counters", {}).get("packets") == 3, 15)
        finally:
            proc.send_signal(signal.SIGTERM)
            assert proc.wait(timeout=10) == 0
        seg = tmp_path / "spool" / "c-term"
        assert (seg / "raw_capture.bin").read_bytes() == b"".join(_pkt(n) for n in (1, 2, 3))
        assert (seg / ".closed").exists()
        assert json.loads((seg / "segment.json").read_text())["closed_at"] is not None
        assert _read_status(tmp_path / "run")["bound"] is False

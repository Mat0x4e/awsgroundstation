"""Live UDP listener for AWS Ground Station's antenna-downlink-demod-decode
dataflow ("Demodulated/Decoded Data/IP Format").

Deployed to /opt/scripts/sync_receiver_listen.py on the sync receiver EC2
instance (infra/modules/sync_pipeline/ec2.tf) and started in the background by
scripts/sync_receiver_arm.sh, ahead of AOS, so the socket is already bound and
draining when Ground Station starts streaming.

*** OPEN RISK -- READ BEFORE TRUSTING OUTPUT ***
AWS documents that demod/decode dataflows deliver a "VITA-49 Extension"
packet format that is explicitly DIFFERENT from the "VITA-49 Signal Data/IP
Format" used by DigIF (antenna-downlink) dataflows, and that the exact
byte-level layout is provided during satellite onboarding, not published.
This script's packet parsing is adapted from scripts/vita49_extract.py /
vita49_pcap_extract.py (the DigIF reference, itself an exploratory script with
a hardcoded assumption of a fixed 7-word/28-byte header), on the working
assumption that the demod/decode Extension packet uses the same 4-byte
big-endian VITA-49 header (packet type in top 4 bits, size in low 16 bits,
in 32-bit words including the header) with a Signal Data payload that IS the
decoded CCSDS frame stream (UncodedFramesEgress -- post-Viterbi, post-NRZ-M,
each frame still carrying its CCSDS attached sync marker, since Reed-Solomon
correction and PN derandomization have NOT been applied -- see
infra/modules/sync_pipeline/groundstation.tf's header comment). If real
traffic does not sync in RT-STPS (frame_sync repeatedly failing to lock),
capture a short raw sample with --raw-passthrough and inspect it by hand
against the onboarding-provided spec before assuming this parser is wrong --
it may instead be a header-length variant (the C/T/TSI/TSF flag bits change
header length by up to 5 words, which vita49_extract.py's fixed 7-word
assumption does not account for).

Usage:
    sync_receiver_listen.py <port> <output_file> [--raw-passthrough] [--raw-tee PATH]

  --raw-passthrough: write raw UDP payloads (no VITA-49 header parsing) to
    output_file instead. Useful for capturing a sample to inspect by hand if
    the parsed-frame output doesn't sync in RT-STPS.

  --raw-tee PATH: ALSO write every raw UDP payload to PATH, in addition to the
    normal parsed-frame (or --raw-passthrough) output. Use this to capture a
    replayable raw sample while still feeding RT-STPS in real time -- the tee
    does not replace the main output. See docs/SYNC_PIPELINE.md's
    "Packet-format validation gate" section.

Writes newline-free, concatenated decoded-frame bytes to output_file --
directly consumable by rt-stps/bin/batch.sh the same way a SatDump .cadu is
(see scripts/aggregation.sh's Step 3), since both are a stream of
sync-marker-delimited CCSDS frames.

Stops on SIGTERM (sent by sync_receiver_finish.sh) or SIGINT, flushing and
closing the output file cleanly first.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import signal
import socket
import sys
import time
from pathlib import Path
from typing import Optional

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("sync_receiver_listen")

RECV_BUFFER_SIZE = 65536  # generous -- UDP payloads here are well under the 1500 MTU set on the dataflow endpoint
STATS_LOG_INTERVAL_SECONDS = 30

# Readiness marker files written by this listener; polled by sync_receiver_arm.sh.
#
# READY_MARKER     -- created immediately after successful socket.bind().
#                     sync_receiver_arm.sh polls this for up to 15 s to confirm
#                     the UDP socket is accepting before emitting the
#                     ReceiverReadyFailure=0 metric.
#
# RECEIVING_MARKER -- created on first packet arrival.
#                     NOT required at arm time (AOS may not have happened yet
#                     during PREPASS); written for post-hoc diagnosis only.
READY_MARKER = "/var/run/sync_receiver_ready"
RECEIVING_MARKER = "/var/run/sync_receiver_receiving"

_shutdown = False


def _handle_signal(signum, _frame):
    global _shutdown
    logger.info(json.dumps({"action": "signal_received", "signal": signum}))
    _shutdown = True


DEFAULT_DATA_TYPES = (0, 1, 2, 3)
CONTEXT_TYPES = (4, 5)
DROP_REASONS = ("unsupported", "malformed", "empty", "truncated")


def header_words_for(pkt_type: int, c: int, tsi: int, tsf: int) -> int:
    """Header length in 32-bit words for a data packet (design 5.4).

    1 header word, +1 stream id (types 1 and 3), +2 class id (C), +1 integer
    timestamp (TSI != 0), +2 fractional timestamp (TSF != 0).
    """
    return (
        1
        + (1 if pkt_type in (1, 3) else 0)
        + (2 if c else 0)
        + (1 if tsi else 0)
        + (2 if tsf else 0)
    )


class PacketResult:
    """Outcome of parsing one datagram.

    kind is one of: "frame", "context", or a drop reason from DROP_REASONS.
    payload is set only for kind == "frame". padded is True when the datagram
    is longer than the size the header declares (accepted, counted).
    key is the (type, C, T, TSI, TSF) combination, or None if the first word
    could not be decoded.
    """

    __slots__ = ("kind", "payload", "padded", "key")

    def __init__(self, kind, payload=None, padded=False, key=None):
        self.kind = kind
        self.payload = payload
        self.padded = padded
        self.key = key


def parse_packet(packet: bytes, data_types=DEFAULT_DATA_TYPES) -> PacketResult:
    """Parse one datagram from the VITA-49 flag bits (no fixed header length).

    First word: bits 31-28 type, 27 C (class id), 26 T (trailer), 23-22 TSI,
    21-20 TSF, 15-0 size in words including the header. Types 4 and 5 are
    context packets (counted, never written). Types in ``data_types`` are
    data; any other type is "unsupported". Size problems are "truncated"
    (size beyond the datagram), "malformed" (size smaller than the header or
    datagram shorter than a header word) and "empty" (no payload words).
    """
    if len(packet) < 4:
        return PacketResult("malformed")

    header = int.from_bytes(packet[:4], "big")
    pkt_type = (header >> 28) & 0xF
    c = (header >> 27) & 0x1
    t = (header >> 26) & 0x1
    tsi = (header >> 22) & 0x3
    tsf = (header >> 20) & 0x3
    size_words = header & 0xFFFF
    key = (pkt_type, c, t, tsi, tsf)

    if pkt_type in CONTEXT_TYPES:
        return PacketResult("context", key=key)
    if pkt_type not in data_types or pkt_type not in (0, 1, 2, 3):
        return PacketResult("unsupported", key=key)

    size_bytes = size_words * 4
    if size_bytes > len(packet):
        return PacketResult("truncated", key=key)

    hdr_words = header_words_for(pkt_type, c, tsi, tsf)
    if size_words < hdr_words:
        return PacketResult("malformed", key=key)

    payload_words = size_words - hdr_words - (1 if t else 0)
    if payload_words <= 0:
        return PacketResult("empty", key=key)

    start = hdr_words * 4
    payload = packet[start : start + payload_words * 4]
    return PacketResult(
        "frame", payload=payload, padded=size_bytes < len(packet), key=key
    )


def extract_frame_payload(packet: bytes, data_types=DEFAULT_DATA_TYPES) -> Optional[bytes]:
    """Return the decoded-frame bytes of one datagram, or None if it carries none."""
    return parse_packet(packet, data_types).payload


class Counters:
    """Parse outcome counters plus the (type, C, T, TSI, TSF) combinations seen."""

    def __init__(self):
        self.packets = 0
        self.bytes = 0
        self.frames = 0
        self.bytes_written = 0
        self.context = 0
        self.padded = 0
        self.drops = {r: 0 for r in DROP_REASONS}
        self.header_stats = {}

    def record(self, packet: bytes, result: PacketResult) -> None:
        self.packets += 1
        self.bytes += len(packet)
        if result.key is not None:
            name = "type=%d,C=%d,T=%d,TSI=%d,TSF=%d" % result.key
            self.header_stats[name] = self.header_stats.get(name, 0) + 1
        if result.kind == "frame":
            self.frames += 1
            self.bytes_written += len(result.payload)
            if result.padded:
                self.padded += 1
        elif result.kind == "context":
            self.context += 1
        else:
            self.drops[result.kind] += 1

    def to_dict(self) -> dict:
        return {
            "packets": self.packets,
            "bytes": self.bytes,
            "frames": self.frames,
            "bytes_written": self.bytes_written,
            "context": self.context,
            "padded": self.padded,
            "drops": dict(self.drops),
            "header_stats": dict(self.header_stats),
        }


# ---------------------------------------------------------------------------
# Service mode (systemd unit sync-receiver-listener, design 5.2 / 5.4)
# ---------------------------------------------------------------------------

# The DDX owns the WAN port (Ground Station -> DDX, DTLS). The listener only
# ever receives the decrypted stream DDX forwards on the LAN port over loopback,
# so it must never bind the WAN port nor a wildcard address (P3).
WAN_PORT = 55888
WILDCARD_BINDS = ("", "0.0.0.0", "::")
SERVICE_RCVBUF = 16 * 1024 * 1024
STATUS_DIR_DEFAULT = "/run/sync_receiver"
STATUS_INTERVAL_SECONDS = 5.0
RECV_TIMEOUT_SECONDS = 1.0


def validate_service_bind(bind: str, port: int) -> Optional[str]:
    """Return an error string if the service must refuse this bind, else None."""
    if bind in WILDCARD_BINDS:
        return "refusing wildcard bind %r (listener is loopback only)" % bind
    if port == WAN_PORT:
        return "refusing WAN port %d (owned by the dataflow endpoint application)" % WAN_PORT
    if not 1 <= port <= 65535:
        return "port %d out of range" % port
    return None


def _utc_iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _atomic_write_json(path, obj) -> None:
    """Write JSON so a reader never sees a partial file (tmp + rename)."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, sort_keys=True))
    os.replace(str(tmp), str(path))


class ServiceListener:
    """State of the service-mode listener: counters, status file, ticks.

    Socket handling lives in ServiceRunner; this class is driven by
    on_datagram() and tick() so tests can exercise it without timing.
    """

    def __init__(
        self,
        bind,
        port,
        spool,
        status_dir,
        data_types=DEFAULT_DATA_TYPES,
        clock=time.time,
        mono=time.monotonic,
        status_interval=STATUS_INTERVAL_SECONDS,
    ):
        self.bind = bind
        self.port = port
        self.spool = Path(spool)
        self.status_dir = Path(status_dir)
        self.data_types = data_types
        self.clock = clock
        self.mono = mono
        self.status_interval = status_interval
        self.counters = Counters()
        self.bound = False
        self.rcvbuf = 0
        self.started_at = clock()
        self.contact_id = None
        self.contact_source = "none"
        self.segment_name = None
        self._next_status = 0.0

    def status(self) -> dict:
        c = self.counters.to_dict()
        header_stats = c.pop("header_stats")
        return {
            "bound": self.bound,
            "bind": "%s:%d" % (self.bind, self.port),
            "rcvbuf": self.rcvbuf,
            "started_at": _utc_iso(self.started_at),
            "heartbeat": self.clock(),
            "contact_id": self.contact_id,
            "contact_source": self.contact_source,
            "segment": self.segment_name,
            "counters": c,
            "header_stats": header_stats,
        }

    def write_status(self) -> None:
        try:
            self.status_dir.mkdir(parents=True, exist_ok=True)
            _atomic_write_json(self.status_dir / "status.json", self.status())
        except OSError as e:
            logger.warning(json.dumps({"action": "status_write_error", "error": str(e)}))

    def on_datagram(self, data: bytes) -> None:
        result = parse_packet(data, self.data_types)
        self.counters.record(data, result)

    def tick(self) -> None:
        now = self.mono()
        if now >= self._next_status:
            self.write_status()
            self._next_status = now + self.status_interval


class ServiceRunner:
    """Owns the UDP socket and the single-threaded receive loop."""

    def __init__(self, listener, recv_timeout=RECV_TIMEOUT_SECONDS):
        self.listener = listener
        self.recv_timeout = recv_timeout
        self.sock = None
        self._stop = False

    def request_stop(self) -> None:
        self._stop = True

    def open_socket(self) -> bool:
        """Bind the loopback socket. On failure write bound=false and return False."""
        L = self.listener
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, SERVICE_RCVBUF)
        except OSError as e:
            logger.warning(json.dumps({"action": "rcvbuf_request_error", "error": str(e)}))
        L.rcvbuf = sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF)
        try:
            sock.bind((L.bind, L.port))
        except OSError as e:
            sock.close()
            L.bound = False
            logger.error(
                json.dumps(
                    {"action": "bind_failed", "bind": L.bind, "port": L.port, "error": str(e)}
                )
            )
            L.write_status()
            return False
        sock.settimeout(self.recv_timeout)
        self.sock = sock
        L.bound = True
        logger.info(
            json.dumps(
                {
                    "action": "listener_bound",
                    "bind": L.bind,
                    "port": L.port,
                    "rcvbuf_requested": SERVICE_RCVBUF,
                    "rcvbuf_granted": L.rcvbuf,
                }
            )
        )
        L.write_status()
        return True

    def serve(self) -> None:
        L = self.listener
        while not self._stop:
            L.tick()
            try:
                data, _addr = self.sock.recvfrom(RECV_BUFFER_SIZE)
            except socket.timeout:
                continue
            except OSError as e:
                logger.error(json.dumps({"action": "recv_error", "error": str(e)}))
                continue
            L.on_datagram(data)
        L.bound = False
        L.write_status()
        self.sock.close()


def run_service(args, install_signals: bool = True) -> int:
    err = validate_service_bind(args.bind, args.port)
    if err:
        logger.error(json.dumps({"action": "bind_refused", "error": err}))
        return 2
    data_types = tuple(int(x) for x in args.data_types.split(",") if x.strip())
    listener = ServiceListener(
        args.bind, args.port, args.spool, args.status_dir, data_types=data_types
    )
    runner = ServiceRunner(listener)
    if not runner.open_socket():
        return 1
    if install_signals:
        signal.signal(signal.SIGTERM, lambda *_: runner.request_stop())
        signal.signal(signal.SIGINT, lambda *_: runner.request_stop())
    runner.serve()
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("legacy_port", nargs="?", type=int, metavar="port")
    parser.add_argument("output_file", nargs="?")
    parser.add_argument("--service", action="store_true", help="Run as the systemd service")
    parser.add_argument("--bind", default="127.0.0.1", help="Service bind address (loopback)")
    parser.add_argument("--port", type=int, default=50000, help="Service LAN port")
    parser.add_argument("--spool", default="/var/lib/sync_receiver/spool")
    parser.add_argument("--status-dir", default=STATUS_DIR_DEFAULT)
    parser.add_argument(
        "--raw-passthrough",
        action="store_true",
        help="Write raw UDP payloads without VITA-49 header parsing",
    )
    parser.add_argument(
        "--raw-tee",
        metavar="PATH",
        default=None,
        help=(
            "Also write every raw UDP payload to PATH (tee -- in addition to the "
            "normal parsed-frame output, not instead of). Enables replay of a pass "
            "if the parsed stream fails RT-STPS frame_sync. See docs/SYNC_PIPELINE.md."
        ),
    )
    parser.add_argument(
        "--data-types",
        default=",".join(str(x) for x in DEFAULT_DATA_TYPES),
        help="Comma-separated VITA-49 packet types treated as data (default 0,1,2,3)",
    )
    args = parser.parse_args()
    if args.service:
        sys.exit(run_service(args))
    if args.legacy_port is None or args.output_file is None:
        parser.error("port and output_file are required unless --service is given")
    data_types = tuple(int(x) for x in args.data_types.split(",") if x.strip())

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16 * 1024 * 1024)
    sock.bind(("0.0.0.0", args.legacy_port))
    sock.settimeout(1.0)  # so the loop can notice _shutdown even with no traffic

    # Write the ready marker immediately after bind.
    # sync_receiver_arm.sh polls READY_MARKER for up to 15 s to confirm the
    # socket is accepting before emitting ReceiverReadyFailure=0.
    try:
        Path(READY_MARKER).touch()
    except OSError as e:
        logger.warning(json.dumps({"action": "ready_marker_error", "error": str(e)}))
    logger.info(json.dumps({"action": "listener_bound", "port": args.legacy_port}))

    logger.info(
        json.dumps(
            {
                "action": "listener_started",
                "port": args.legacy_port,
                "output_file": args.output_file,
                "raw_passthrough": args.raw_passthrough,
                "raw_tee": args.raw_tee,
            }
        )
    )

    counters = Counters()
    first_packet_seen = False
    last_stats_log = time.monotonic()

    # Open the optional raw-tee file alongside the main output.
    # When --raw-tee is not given, nullcontext() yields None and no tee is written.
    tee_ctx = open(args.raw_tee, "wb") if args.raw_tee else contextlib.nullcontext()

    with open(args.output_file, "wb") as out, tee_ctx as tee_out:
        while not _shutdown:
            try:
                packet, _addr = sock.recvfrom(RECV_BUFFER_SIZE)
            except socket.timeout:
                continue
            except OSError as e:
                logger.error(json.dumps({"action": "recv_error", "error": str(e)}))
                continue

            # Always tee the raw UDP payload when --raw-tee was given.
            # This is independent of --raw-passthrough: both the tee and the
            # parsed output are written in the same pass.
            if tee_out is not None:
                tee_out.write(packet)

            result = parse_packet(packet, data_types)
            counters.record(packet, result)
            if args.raw_passthrough:
                out.write(packet)
            elif result.kind == "frame":
                out.write(result.payload)

            # First-packet arrival: write receiving marker and log.
            # NOTE: NOT required at arm time (PREPASS runs before AOS, so no
            # packets may have arrived yet). Written for post-hoc diagnosis only.
            if not first_packet_seen:
                first_packet_seen = True
                try:
                    Path(RECEIVING_MARKER).touch()
                except OSError as e:
                    logger.warning(
                        json.dumps({"action": "receiving_marker_error", "error": str(e)})
                    )
                logger.info(json.dumps({"action": "first_packet_received", "port": args.legacy_port}))

            now = time.monotonic()
            if now - last_stats_log >= STATS_LOG_INTERVAL_SECONDS:
                logger.info(
                    json.dumps(
                        dict(action="listener_stats", **counters.to_dict())
                    )
                )
                last_stats_log = now

        out.flush()
        if tee_out is not None:
            tee_out.flush()

    sock.close()
    logger.info(
        json.dumps(
            dict(action="listener_stopped", **counters.to_dict())
        )
    )


if __name__ == "__main__":
    main()

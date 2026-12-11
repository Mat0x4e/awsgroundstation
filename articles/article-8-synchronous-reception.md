# Receiving a Satellite Live: Synchronous Delivery with AWS Ground Station

AWS Ground Station delivers a downlink in two ways. Asynchronous delivery writes raw digitized radio to S3 after the contact. Synchronous delivery demodulates and decodes on the antenna side and streams the decoded frames to a receiver during the contact. The second mode moves roughly thirty times less data, but it removes the safety net: the receiver must be ready before the satellite rises, and the stream is encrypted with DTLS, which a plain UDP socket cannot read. This article describes the mechanics of the synchronous path as built for NOAA-20: delivery modes, the dataflow endpoint, the DTLS layer, the receiver lifecycle, the packet framing and the network patterns that make it work.

This is Part 8. [Part 7](./article-7-well-architected.md) explains why the two paths share everything after the frames. [Part 3](./article-3-pragmatic-pivot.md) and [Part 4](./article-4-file-formats.md) cover the asynchronous chain and the file formats. [Part 9](./article-9-testing-lessons.md) covers the testing procedure and lessons.

## Two delivery modes

| | Asynchronous (DigIF) | Synchronous (demod/decode) |
|---|---|---|
| Antenna configuration | `AntennaDownlinkConfig` with `S3RecordingConfig` | `AntennaDownlinkDemodDecodeConfig` with `UncodedFramesEgress` |
| Delivery | `.pcap` chunks in S3 after the contact | live UDP stream during the contact |
| Volume per ~10 min contact | ~43-59 GB (22-27 chunks of ~2.18 GB) | decoded bitstream only (about 1/30) |
| Safety net | S3 holds the data; replayable | none before the receiver; replayable after the upload |
| Receiver software | none | AWS dataflow endpoint application (DDX) |

The synchronous profile demodulates QPSK, applies Viterbi rate 1/2 and NRZ-M, and emits uncoded frames. The business case is smaller data and a shorter chain. The cost is operational: the capture depends on a live component being healthy at acquisition of signal (AOS). A contact at Stockholm 1 costs about $105, so a missed capture is an expensive failure.

## The dataflow endpoint and its network interfaces

A dataflow endpoint group is the destination that a mission profile streams to. Two network interfaces are involved. Ground Station creates an interface in the customer subnet, carrying the endpoint group's security group, and this interface originates the stream. The endpoint address itself sits on a separate, standalone interface of the receiver, attached as `eth1` and kept when the instance is replaced. The receiver also has `eth0`, its primary interface.

![Synchronous reception architecture](./diagrams/out/article-8-sync-reception.png)

**Fig 1** - The antenna streams to the receiver; the receiver uploads frames to S3; the frames join the aggregation job shared with the asynchronous path. EventBridge starts and verifies the receiver at PREPASS and runs the finish state machine at the end of the contact.

## DTLS: why a plain socket sees nothing

Contact 9, on a plain UDP listener, captured about one packet per second of roughly 127 bytes for the whole pass, and no frames. Every packet began with the bytes `16 fe ff`: a DTLS handshake record, type ClientHello, protocol version DTLS 1.2. Dataflow endpoint streams are encrypted with DTLS using self-signed certificates. Ground Station opens a session and streams only once the endpoint answers the handshake. A raw socket never answers, so the client keeps retransmitting the ClientHello and the contact ends `FAILED` with an empty error message.

The remedy is the AWS dataflow endpoint application (DDX), distributed as a private AMI shared after onboarding. Inspection of the AMI showed that replaying the recorded ClientHello at the stream port produces a 48-byte HelloVerifyRequest: the application answers the handshake. A canary that sends plain UDP proves only that the network path works; the endpoint software is part of the path and belongs in the design before the first paid contact.

## From the WAN socket to the listener

```mermaid
flowchart LR
  GS["Ground Station ENI"] -->|"DTLS 1.2, UDP 55888"| W["DDX WAN<br/>eth1:55888"]
  W -->|"decrypt, unpack"| L["DDX LAN udpClient<br/>127.0.0.1:50000"]
  L -->|"plain UDP datagrams"| P["listener service<br/>spool per contact"]
  P -->|"upload"| S["S3 frames"]
```

**Fig 2** - DDX binds the dataflow address on `eth1`, port 55888, and sends each decrypted datagram to the loopback address on port 50000. The stream definition uses framing and packing on the WAN side (`wanProtocol: Sink`, MTU 1450).

Two constraints come from the AMI. DDX pins itself to CPUs 2 to 15, so a 2-vCPU instance fails with `status=215/CPUAFFINITY`; the receiver is a `c6i.xlarge` and the instance type is restricted by a Terraform validation list. A first-boot unit also rewrites the stream device to the interface of the first default route, so the stream is written explicitly with `eth1` and saved.

## Receiver lifecycle

```mermaid
sequenceDiagram
  participant EB as EventBridge
  participant ARM as receiver_arm
  participant EC2 as Receiver
  participant SFN as State machine
  EB->>ARM: PREPASS (T-600 s)
  ARM->>EC2: tag contact id, start
  Note over EC2: boot starts DDX and listener
  ARM->>EC2: health checks C1..C7 (up to 120 s)
  Note over EC2: AOS, stream, spool
  EB->>SFN: COMPLETED or FAILED
  SFN->>EC2: finish: rotate, evidence, raw, frames
  SFN->>EC2: stop
```

**Fig 3** - Nothing is armed per contact. The Lambda tags the instance with the contact id, starts it and verifies readiness; the listener reads the tag through the instance metadata service.

The design removes every pre-AOS command from the capture path. DDX and the listener are boot-time services, so a Lambda failure produces an alarm, not a lost pass. The seven read-only checks cover DDX, the stream definition, the WAN bind, the listener, the contact match, the routes and provisioning. Finish runs on both `COMPLETED` and `FAILED`: evidence is uploaded first, then the raw capture, then frames. A failed contact notifies and skips aggregation. Ten minutes of pre-pass cover instance start, agent registration and verification; the measured time to ready is still pending the dry run.

## Framing and the shared chain

Decrypted datagrams are VITA-49 packets. The sync format is documented as differing from the DigIF format, and the exact layout is provided at onboarding. The listener therefore derives the header length from the header flags: one word, plus one for a stream identifier, two for a class identifier, one for integer timestamps, two for fractional timestamps, with an optional trailer word. It keeps a raw copy of every datagram, so a wrong assumption costs no data. This layout is unverified against real traffic.

Payloads are written as CCSDS frames (CADU) and uploaded to S3. From there the path is the one used for asynchronous data: RT-STPS, then CSPP. One parameter differs. The egress carries pseudo-noise randomization and no Reed-Solomon, so aggregation runs with `PN_ENCODED=true`. Setting it the wrong way makes RT-STPS discard every frame.

## Security groups and routing

Two Ground Station patterns exist and their security groups differ.

| Pattern | Traffic origin | Security group |
|---|---|---|
| Ground Station agent | public addresses | ingress from the Ground Station prefix list |
| Dataflow endpoint | private address of the Ground Station interface in the subnet | self-referencing UDP ingress and egress on the stream port; HTTPS egress |

A prefix-list rule never matches endpoint traffic, and a group without UDP egress drops it at the source interface.

Routing has two parts. The only default route is on `eth0`, whose Elastic IP (about $3.6 per month) carries SSM, S3 and CloudWatch traffic; with two interfaces AWS assigns no automatic public address, and the default VPC has no NAT. On `eth1` a source-based rule sends replies from the dataflow address back out of `eth1`, with no default route there. DHCP order alone does not guarantee this: on one boot the default route appeared on `eth1` first and SSM timed out. A networkd drop-in, named to sort after the generated file, removes it, and a health check verifies both properties on every PREPASS.

## Status

The synchronous path has been flown twice and failed twice: contact 8 on configuration faults, contact 9 on the missing DDX. The rebuilt receiver was applied on 2026-12-11; the dry run is pending, no frame has been delivered, and the packet layout is unverified.

## Sources in the repository

- `docs/SYNC_PIPELINE.md`
- `docs/DDX_AMI_INSPECTION.md`
- `.kiro/specs/sync-receiver-ddx/design.md` (sections 1, 2, 5)
- `docs/GLOSSARY.md`
- `.kiro/skills/aws-ground-station/SKILL.md`
- `.kiro/steering/aws-knowledge.md` (DTLS, DDX and security group entries)
- `articles/diagrams/article-8-sync-reception.yaml`

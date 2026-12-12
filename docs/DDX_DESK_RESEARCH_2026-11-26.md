# DDX / dataflow endpoint application - investigation findings

> **Historical record, superseded the same day (2026-11-26).** This is the desk research done
> before the AMI was inspected. Verified facts are in [`DDX_AMI_INSPECTION.md`](DDX_AMI_INSPECTION.md);
> the design that followed is the spec [`.kiro/specs/sync-receiver-ddx`](../.kiro/specs/sync-receiver-ddx/design.md);
> what happened at cutover is in the spec's `tasks.md` "Cutover findings" (F1-F3).
>
> Points below that were later settled or corrected:
> - **IAM / first boot:** DDX does NOT need S3 access or `AmazonS3ReadOnlyAccess` at first boot (the
>   AWS reinstall service only runs when a flag file exists). The receiver role was left unchanged.
> - **NIC naming:** the DDX AMI uses legacy names; the dataflow interface is `eth1`.
> - **Instance size:** DDX needs at least 4 vCPUs (`CPUAffinity=2..15`); a 2-vCPU type does not start it.
> - **AMI inspection (section 6):** done on 2026-11-26; no longer an open point.
> - **DDX REST output:** the stream API returns DDX's own attribute model, not the flat
>   `display_all_streams.py` shape (cutover finding F1, 2026-12-11).
> - **Listener behind DDX:** confirmed at cutover: DDX on `eth1:55888`, listener on `127.0.0.1:50000`.
>
> Still useful here: the AWS documentation citations, the analysis of the AWS `AquaSnppJpss.yml`
> template, and the byte-level decode of contact #9's ClientHello (section 5.3). Account-specific
> identifiers below (account, the instance and ENI of that time, since terminated) are kept as recorded.

Date: 2026-11-26. Read-only investigation. No repo file modified, no instance launched.
Account 471112743408, eu-central-1. Labels used: **[doc]** AWS documentation, **[template]** AWS
CloudFormation template `AquaSnppJpss.yml` (downloaded read-only from
`s3://groundstation-cloudformation-templates-eu-central-1/`, the same one used in trial 3),
**[ref-code]** AWS sample repo code, **[aws-api]** read from this account, **[inferred]**,
**[unknown]**.

## 1. Summary (answers first)

1. **Contact #9 failed because the receiver was not running the dataflow endpoint application
   (DataDefender, "DDX", by RT Logic, v2.6.2).** Ground Station is a DTLS *client*; DDX is the
   DTLS endpoint on the WAN side (eth1:55888) and forwards the decrypted stream as plain UDP to a
   local port (`lo`:50000 in every AWS example). Our raw UDP socket never answered, so no frames
   were sent. Nothing else in the contact #9 chain (ENI, SG, arm, KMS) is implicated.
2. **Fix = rebuild the receiver instance from the shared AMI `groundstation-al2023-ddx2.6.2-ami-*`
   ("DDX 2.6.2 Only", no qRadio)**, create one DDX stream (WAN eth1:55888 -> LAN lo:50000), save it
   as DDX default config, and re-point our listener from `0.0.0.0:55888` to `127.0.0.1:50000`.
   **Our listener must NOT keep binding 55888**: DDX owns that port.
3. **What can stay**: DFEG (`awscc_groundstation_dataflow_endpoint_group.receiver`), the secondary
   ENI 172.31.23.74 (it is a standalone resource, `DeleteOnTermination=false`), mission profile and
   configs, EIP, buckets, KMS, state machine shape, aggregation chain, SG rules (with one check).
   Replacing the instance does **not** break the DFEG binding because the DFEG points at the ENI's
   private IP, not at the instance.
4. **Installing DDX on the existing ECS AL2023 instance is not a realistic option**: DDX ships
   inside the private AMI (the installer is not public; the AWS troubleshooting page says its
   startup downloads installation files from S3, bucket unknown). Rebuild from the AMI.
5. **Correction to the contact #9 write-up**: the ClientHello is **DTLS 1.2**, not 1.0. Record
   layer version is `fe ff` (DTLS 1.0 value, conventional in DTLS 1.2 ClientHellos) but the
   ClientHello `client_version` is `fe fd` (DTLS 1.2). Parsed from `raw_capture.bin` (see 5.3).
6. **Dry run**: the DTLS leg can be exercised only *partially* offline: replay the captured
   ClientHello and/or run an OpenSSL/GnuTLS DTLS 1.2 client against DDX's eth1:55888 from an
   instance in the DFEG security group, then inject plain UDP into `127.0.0.1:50000` to test
   listener + shared chain. What cannot be validated before a paid contact: the real
   application-layer framing inside the DTLS session and the real VITA-49 Extension payload. A
   passing synthetic test is necessary, not sufficient. The digital twin does not help (no data
   delivery).
7. **Biggest unknowns** (section 8): exact DDX local output format for UncodedFramesEgress,
   whether the WAN protocol inside DTLS needs a DDX-specific peer, DDX config/log paths beyond
   those quoted by AWS, instance-role permissions DDX needs at first boot, SSM agent presence in
   the AMI. An AMI inspection (section 6) would close most of them for under 1 USD.

## 2. Q1 - What the dataflow endpoint application (DDX) is

### Role [doc]
- "A networking application that is used by AWS Ground Station to send and receive data between the
  AWS Ground Station antenna locations, and your Amazon EC2 instances. It can be used for the uplink
  and downlink of data." (https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.ec2-configuration.html)
- "DataDefender (DDX) is an example of a dataflow endpoint application currently supported by AWS
  Ground Station" (https://docs.aws.amazon.com/ground-station/latest/ug/troubleshooting-contact.html).
- The reference EOS pipeline calls it "RT Logic's Data Defender software"
  (https://github.com/awslabs/aws-groundstation-eos-pipeline).
- Available only as private AMIs shared after onboarding; the AMIs with AWS Ground Station Agent
  are public (ec2-configuration page). DDX and qRadio (SDR) are separate components.

### How it terminates DTLS
- "Dataflow endpoint streams are encrypted using DTLS ... using self-signed certificates, and
  doesn't require additional configuration."
  (https://docs.aws.amazon.com/ground-station/latest/ug/security.encryption-during-transit.html)
- Data path [doc, dataflows.vpc-configuration.html]: data goes from a Ground Station-owned VPC
  through a cross-account ENI into your VPC, to your instance's ENI; "the installed dataflow
  endpoint application will then forward it to the IP and port you specified in your setup".
- Evidence from our account [aws-api + raw capture]: Ground Station *initiates* the DTLS session
  (ClientHello to 172.31.23.74:55888). So DDX is the DTLS server side on the WAN port. [inferred
  from the direction of the ClientHello; the AWS pages do not say "server" explicitly.]

### Configuration [template, doc]
No config file is hand-edited. The AWS UserData (example page and `AquaSnppJpss.yml`) does:
1. Write `/opt/aws/groundstation/customer_stream_config.json`:
```json
{ "ddx_streams": [ {
    "streamName": "Downlink", "maximumWanRate": 4000000000,
    "lanConfigDevice": "lo", "lanConfigPort": 50000,
    "wanConfigDevice": "eth1", "wanConfigPort": 55888, "isUplink": false } ] }
```
2. Wait until something listens on `:80` (DDX web UI/API; `netstat -lnt | awk '$4 ~ /:80$/'`).
3. Run `python3 /opt/aws/groundstation/bin/configure_streams.py --configFileName <json>` (AL2023
   uses `python3`, AL2 uses `python`). Retry up to 6x, 10 s apart: DDX answers on :80 before it
   accepts a stream create (first attempt can return HTTP 400; comment in the template).
4. `sleep 2; python3 /opt/aws/groundstation/bin/save_default_config.py` so the stream survives
   stop/start. The template's Lambda only does `StartInstances` at PREPASS and `StopInstances` at
   POSTPASS, so DDX must come up on boot with the saved stream (no per-contact reconfiguration).
- How DDX "learns" the endpoint name/IP: **it does not**. The DFEG (name, address
  172.31.23.74:55888) lives in Ground Station; DDX only needs to listen on the device/port that
  the DFEG address resolves to. `wanConfigDevice` must be the device carrying that ENI IP (eth1 =
  the secondary ENI, device index 1 in the template and in our instance).
- Troubleshooting page confirms the UI fields: Stream Wizard > WAN Transport "WAN to LAN",
  WAN Port (default 55888), Local Endpoint Port (default 50000).

### Local egress [doc + ref-code]
- Doc: "Once received, the data is available for consumption via UDP port 50000 on the loopback
  adapter of the receiver instance" (example page, "Where do I receive my data?").
- ref-code (awslabs/aws-groundstation-eos-pipeline `python/awsgs.py`, `receivedata.py`, Aqua era):
  binds a UDP socket on **127.0.0.1:50000**, buffer 409600, and strips the VITA-49 header of every
  datagram with `extractVrtPayloadFromBin`, documented as "Expects VITA 49.2 AWS Uncoded Frame
  Data Format". Header length = 4 + 4 (stream id, types 0001/0011/0100/0101) + 8 (class id) +
  12 (timestamps) bytes, i.e. **28 bytes when all present, but variable otherwise**. The result
  (concatenated payloads) goes to `rt-stps/bin/batch.sh` directly. (In that sample the
  `startUdpListenerSimple` helper actually does strip the header, despite the comment.) This is
  third-party sample code for Aqua; the authoritative layout is the onboarding document.
- So after DDX: UDP datagrams, one VITA-49.2 packet each, framing = datagram boundaries, payload =
  UncodedFramesEgress bytes (CADUs with ASM, not PN-derandomized, not RS-corrected, as our
  `groundstation.tf` header comment already states).

### Start/stop, logs [doc]
- systemd unit `rtlogic-ddx` (`sudo systemctl start rtlogic-ddx`); process
  `/opt/rtlogic/ddx/bin/ddx -m/opt/rtlogic/ddx/modules -p/opt/rtlogic/ddx/plugins
  -c/opt/rtlogic/ddx/bin/ddx.xml -umask=077 -daemon ...`.
- Logs/diagnostics named by AWS: `/var/log/user-data.log`, `/opt/aws/groundstation/.startup.out`.
  DDX's own log directory is **[unknown]** (not documented).
- Web UI on port 80 (reach by SSH port-forward `-L 8080:localhost:80`; with SSM Session Manager use
  `AWS-StartPortForwardingSession` instead since our SG has no inbound SSH/80).

### Licensing [unknown]
No licence step appears in the AWS UserData or docs; DDX comes licensed inside the AMI shared
after onboarding, subject to https://aws.amazon.com/service-terms (referenced by the EC2 page).
Anything beyond that (per-hour fee, key file) is not documented publicly. The AMI has
`UsageOperation: RunInstances` (no marketplace billing product) [aws-api], which suggests no
separate metered licence, but that is an inference.

## 3. Q2 - Which AMI, instance type, IAM

### AMI inventory [aws-api]
Owner 575398917104, x86_64, root `/dev/xvda` 40 GiB gp2 (unencrypted snapshot, not describable by
us), `ImdsSupport v2.0`, `BootMode uefi-preferred`, `EnaSupport true`. Refreshed roughly every
3-7 days. Variants (names `groundstation-<os>-ddx2.6.2[...]-ami-<timestamp>`):

| Variant | Description (AMI metadata) | Fit |
|---|---|---|
| `al2023-ddx2.6.2-ami-*` (latest `ami-0da9217abb117f5a1`, 2026-11-23) | "Aws Image Builder Recipe for DDX (v2.6.2) Only AMI" | **Recommended** |
| `al2023-ddx2.6.2-with-qradio6.1.0-8-ami-*` | DDX + qRadio 6.1.0-8 | not needed (SDR for DigIF/modulation) |
| `al2-ddx2.6.2-ami-*`, `al2-ddx2.6.2-with-qradio6.1.0-8-*`, `al2-ddx2.6.2-qradio3.6.0-*` | AL2 variants | not recommended (AL2 is the older OS; AWS's template defaults to AL2023 and its UserData has an explicit AL2023 branch) |
| `*-gs-agent-ami-*` | Ground Station Agent (DigIF only) | wrong product for this path |

- The AWS template's own default ("DDX 2.6.2 Only") resolves to `groundstation-al2023-ddx2.6.2-ami-*`
  via its AMI-lookup Lambda (`AMI_FILTER_DICT`), so AL2023 + DDX-only is the AWS-default pairing.
- **Pin by `describe-images` filter or by explicit AMI id in a variable**, not `most_recent` at
  apply time: the image changes every few days, and an instance must not silently change under a
  booked contact. Current instance has `ignore_changes=[ami, root_block_device]` (ec2.tf), so
  changing the AMI needs `-replace` or removing that ignore. [inferred from ec2.tf]
- Architecture is x86_64; our `c6i.xlarge` is x86_64. OK.

### Instance type [template, doc]
- AWS examples use `m5.4xlarge` in a cluster placement group (the template is also used for
  DigIF/SDR variants; `maximumWanRate` 4 Gbps in the stream). Demod/decode here carries roughly
  tens of Mbit/s (15 Msps QPSK rate 1/2). Our `c6i.xlarge` is far above that on paper.
  Minimum DDX CPU/RAM requirement is **[unknown]**; keep `c6i.xlarge` for the first contact
  unless the AMI inspection or a dry run shows CPU pressure. Placement group is not needed for
  this rate [inferred].
- Two ENIs (eth0 primary + eth1 secondary) are supported by c6i.xlarge (up to 4).

### IAM [template]
`InstanceRole` in `AquaSnppJpss.yml` has four AWS managed policies: `AmazonS3ReadOnlyAccess`,
`AmazonEC2ContainerServiceforEC2Role`, `CloudWatchAgentServerPolicy`, `AmazonEC2RoleforSSM`.
- S3 read: the troubleshooting page says a common startup failure is the VPC not reaching S3
  "to download the installation files". Which bucket and whether the instance role needs access to
  it is **[unknown]**: the managed policy suggests the role is used. Our current role grants S3
  only on our own bucket + SSM core, so **DDX first boot may fail on S3 access** unless the AWS
  bucket is public/anonymous or our role is widened. Also our SG allows egress 443 to 0.0.0.0/0
  (fine) and the instance has an EIP + IGW (fine).
- CloudWatch agent policy: DDX/AWS tooling may ship metrics/logs; unknown if required.
- ECS container role: unlikely to be needed by DDX (probably a leftover of the ECS-optimized
  heritage of the template). [inferred]
- Plan: first boot with the existing receiver role **plus** `AmazonS3ReadOnlyAccess` (matching AWS)
  in the dry run; read `/opt/aws/groundstation/.startup.out` and CloudTrail to see what was
  actually accessed, then narrow to least privilege (rule in the global workflow steering).
- `GroundStationRole` for the DFEG (ENI create/delete) is already correct (contact #9 created the
  ENI): unchanged.

## 4. Q3 - How the official demod/decode example wires the receiver

Source: https://docs.aws.amazon.com/ground-station/latest/ug/examples.pbs-dataflow-endpoint-demod-decode.html
and the full `AquaSnppJpss.yml` [template].

- **Two ENIs**: primary (eth0, instance subnet, SSH/SSM, S3 download) + a standalone
  `AWS::EC2::NetworkInterface` attached at `DeviceIndex: "1"` with `DeleteOnTermination: false`
  ("Floating network interface providing a fixed IP address for AWS Ground Station to connect to").
  **This is exactly our REL-6 design** (ec2.tf `aws_network_interface.receiver` + attachment).
- **DFEG address** = `ReceiverInstanceNetworkInterface.PrimaryPrivateIpAddress` (the secondary
  ENI's IP), port 55888. Ours: 172.31.23.74:55888. Same.
- **DDX stream**: `wanConfigDevice: "eth1"` (the secondary ENI) `wanConfigPort: 55888`, LAN `lo:50000`.
  Note for our rebuild: the device name must be what the AL2023 AMI really calls the second NIC.
  AL2023 normally uses predictable names (`ens6`); AWS uses `eth1` on the AL2023 DDX AMI so the
  AMI presumably forces legacy naming. **[unknown, check in the AMI inspection or first boot]**.
- **Security groups** (two): `DataflowEndpointSecurityGroup` is the SG put on the ENI that Ground
  Station creates in our subnet; egress only UDP 55888 to 10/8, 172.16/12, 192.168/16.
  `InstanceSecurityGroup` is on the receiver ENIs; ingress UDP 55888 from
  `DataflowEndpointSecurityGroup` (+ SSH from a CIDR). Ours: a single SG that references itself for
  ingress and egress UDP 55888 and was validated by contact #9 (946 ClientHellos arrived), so the
  network leg works. **Check**: DDX replies (ServerHello/HelloVerifyRequest) go back to the Ground
  Station ENI's *ephemeral* source port, not 55888. Security groups are stateful, so reply traffic
  for an allowed inbound flow is permitted without an egress rule [general EC2 behaviour, not
  verified in this account]. AWS's own instance SG has no egress restriction. If the handshake
  still stalls in the dry run, widening receiver SG egress UDP to the SG itself (all ports) is the
  first thing to try.
- **After DDX**: VITA-49.2 AWS Uncoded Frame Data datagrams on 127.0.0.1:50000 (section 2).
  Downstream tools: AWS sample writes payloads to a file and runs RT-STPS batch (`jpss1`/`aqua.xml`).
  Ours writes `combined.cadu` + raw tee, then the shared aggregation job (RT-STPS with
  `PN_ENCODED=true`) - consistent.
- **Start/stop**: Lambda `StartInstances` on PREPASS, `StopInstances` after POSTPASS (instance
  shutdown 60-ish s before end). Nothing is "armed" per contact: DDX starts on boot with its saved
  stream. [template]
- Instance profile, role and packaging already listed in section 3.
- Other template facts worth copying: `Monitoring: true`, 40 GiB root (we have a variable),
  `DisableApiTermination: false`.

## 5. Q4 - Gap analysis vs our design

### 5.1 Table

| Area | Today | Needed | Kind |
|---|---|---|---|
| Receiver AMI | plain ECS AL2023 `ami-0c1d2a7ff51b90ae7`, hand-installed scripts, `ignore_changes=[ami,root_block_device]` | `groundstation-al2023-ddx2.6.2-ami-*` pinned by id; replace instance; scripts re-installed | **must change** |
| User data / provisioning | none ("installed manually", checkov skip CKV_AWS_8) | AWS-style UserData: write stream JSON, wait `:80`, `configure_streams.py` retry, `save_default_config.py`; install our `/opt/scripts` (from S3 or inline) | **must change** |
| Instance profile | S3 on our bucket, KMS, PutMetricData, SSM core | + whatever DDX first boot needs (likely S3 read), possibly CloudWatch agent; narrow afterwards | change (unknown scope) |
| Secondary ENI 172.31.23.74 | standalone resource, attached device 1 | unchanged; `eth1` naming to verify | keep |
| DFEG, configs, mission profile | OK (contacts offered, ENI created in #9) | unchanged (endpoint port stays 55888) | keep |
| SG | self UDP 55888 in/out, 443 out | keep; consider UDP egress all-ports to self if DTLS reply stalls; no inbound 80 (use SSM port-forward) | keep + check |
| Listener `sync_receiver_listen.py` | binds `0.0.0.0:55888`, fixed 7-word header | bind `127.0.0.1:50000`; header length from flags (see ref-code) or per onboarding spec; keep `--raw-tee` (now post-DDX) | **must change** |
| `sync_receiver_arm.sh` | starts listener on the UDP port argument | takes LAN port (50000); first verify DDX healthy (`systemctl is-active rtlogic-ddx`, something listening on `:55888` on eth1, stream present); then start listener; alarm if DDX is down | **must change** |
| `receiver_arm` Lambda + `RECEIVER_UDP_PORT` | passes 55888 as listener port | split into WAN port (SG/DFEG/canary, 55888) and LAN port (listener, 50000) env/vars; keep start + SSM arm; allow longer SSM readiness wait for DDX | change |
| `sync_receiver_finish.sh` | stops listener, uploads raw tee + cadu | also upload DDX evidence (`user-data.log`, `.startup.out`, DDX logs, stream stats) **even when no frames**; evidence on FAILED contacts is already an open item | change |
| State machine `step_functions.tf` | WaitForDelivery -> FinishReceiver -> aggregation | shape unchanged; the instance stop timing unchanged | keep |
| Network canary | plain UDP to ENI:55888 | now hits DDX, which will drop it. Re-target: (a) DTLS client canary to eth1:55888 (b) plain UDP injection into `127.0.0.1:50000` via SSM on the instance | change |
| `ssm_drift_check.tf` | checks scripts exist | add DDX checks (service active, stream configured) | change |
| Monitoring `ReceiverReadyFailure` | listener bound | also `DdxReady` (service + stream) | change |
| Terraform `aws_instance.receiver` | `ignore_changes=[ami, root_block_device]` | replace once with the DDX AMI; then decide whether to keep ignoring AMI (recommended: pin id, no ignore) | change (terraform subagent, plan-only) |

### 5.2 Keep the instance or rebuild?
- **Rebuild from the AMI.** DDX is not installable from public sources; AWS ships it in the AMI.
  The existing root volume holds only our hand-installed scripts, which are re-installable.
- **Does replacing the instance break the DFEG binding? No.** The DFEG endpoint address is the
  ENI's private IP 172.31.23.74 (ec2.tf comment REL-6). The ENI is an independent resource with
  `DeleteOnTermination=false` [aws-api: device 1, `false`]. Terraform will detach/re-attach it via
  `aws_network_interface_attachment`. Side effects to expect: new instance id (so
  `RECEIVER_INSTANCE_ID` in the `receiver_arm` Lambda env, the state machine/SSM targets, and any
  alarm dimensions are updated by Terraform), new primary private IP, **EIP re-association** (the
  EIP is bound to the old primary ENI `eni-0dbe8d6b...`, `DeleteOnTermination=true`, so it is
  re-created/re-associated).
- Contact timing: do the swap well outside the pre-pass window of any booked contact.
- Terraform apply rules apply (plan-only for subagents, orchestrator applies after the user agrees).

### 5.3 Contact #9 raw capture, decoded (read-only, S3)
First datagram of `raw_capture.bin` (127 bytes): `16 fe ff | epoch 0000 | seq 000000000000 |
len 0082 || 01 (ClientHello) len 000076 msgseq 0000 fragoff 000000 fraglen 000076 ||
client_version fe fd (DTLS 1.2) | random(32) | sid len 00 | cookie len 00 | cipher suites (len 10):
c030 c02c c028 c024 00ff | extensions: ec_point_formats, supported_groups (x25519, secp256r1,
secp384r1?, secp521r1?), session_ticket, signature_algorithms`. Facts:
- It is an initial DTLS 1.2 ClientHello with **empty cookie**, repeated about once per second:
  the standard DTLS retransmit timer behaviour when no reply arrives.
- Suites: ECDHE-RSA/ECDSA with AES256-GCM-SHA384 and AES256-SHA384. Server certificate type
  (RSA vs ECDSA) must be satisfiable by DDX's self-signed cert; DDX evidently is.
- Consistent with an OpenSSL-based client. Gives a concrete recipe for a mimic client (section 7).

## 6. AMI inspection (OPEN POINT for the user - not decided, not done)

What metadata gave us (no instance needed): description, 40 GiB gp2 root, IMDSv2, ENA, tags none,
snapshot not describable (owned by 575398917104), `describe-image-attribute launchPermission` is
denied (AuthFailure). That is **not enough** to settle:
(a) the exact DDX output format on 50000 and the VITA-49 header variants;
(b) `eth1` vs `ensN` naming, whether DDX auto-starts on boot and the saved-config location;
(c) what the first-boot download needs (bucket, IAM, egress);
(d) SSM agent present, python3 modules, aws cli, awslogs/cloudwatch agent, kernel/UDP buffers;
(e) DDX log/stat paths and an API/UI endpoint we could probe from `sync_receiver_arm.sh`;
(f) whether `configure_streams.py`/`save_default_config.py` call a localhost HTTP API we can use
    to query stream health.

**What an inspection needs to look at**: `/opt/aws/groundstation/bin/*.py` (read the scripts,
they document the DDX API), `/opt/aws/groundstation/.startup.out`, `/etc/systemd/system/rtlogic-ddx.service`
(and what else is enabled), `/opt/rtlogic/ddx/bin/ddx.xml`, `ip link`, `ss -lunp` before and after
`configure_streams.py`, `cloud-init` / `/var/log/user-data.log`, `rpm -qa | grep -i -E 'ddx|rtlogic|amazon-ssm|cloudwatch'`.
**Cost and time (my estimate, prices not re-verified)**: launch one `c6i.large` (or `t3.medium`)
from `ami-0da9217abb117f5a1` in a *separate* subnet/SG, with **no secondary ENI and not attached to
the DFEG** (so no Ground Station side effect), existing receiver role for SSM, no inbound rules,
read via SSM Session Manager, terminate when done: about 30-45 min, on the order of a few US
cents plus 40 GiB gp2 for under an hour (< 0.20 USD total). Side effects to be aware of: a new
instance and role attachment appear in the account; the DDX first-boot S3 download will reveal
the bucket; a second `eth1` is absent so the stream creation may fail (that itself is informative,
and we can add a throwaway ENI to emulate the dataflow ENI). Alternative that avoids launching:
none found (cannot mount a shared snapshot without an instance).

## 7. Q5 - Dry run of the new path (rule: `.kiro/steering/delegation-and-safety.md`)

Rule recap: exercise the real live path, same principals, same instance state at start (stopped),
same network path; list every deviation BEFORE the dry run with how each gap is otherwise
validated; record it in the contact's `docs/CONTACTS.md` entry.

### 7.1 Is there a way to exercise the DTLS leg offline?
- **Digital twin**: no. No data delivery on twin stations
  (https://docs.aws.amazon.com/ground-station/latest/ug/digital-twin.html, already in
  `.kiro/skills/.../sync-and-digital-twin.md`) and our account is not onboarded to it.
- **DDX loopback/test mode**: none documented. The AWS pages mention only the web UI stream wizard.
  **[unknown]** whether DDX has a hidden self-test; the AMI inspection can look.
- **DTLS-speaking canary (feasible)**, three levels, cheapest first, all from an instance in the
  receiver SG so SG behaviour is identical to the Ground Station ENI's (same SG, same subnet):
  1. **ClientHello replay**: send the captured 127-byte datagram (from `raw_capture.bin`) to
     `172.31.23.74:55888` and watch for a reply (HelloVerifyRequest or ServerHello, ~hundreds of
     bytes) with `tcpdump`/Python. Proves DDX is up, bound on eth1, and answers a real Ground
     Station ClientHello. Zero new tooling.
  2. **Full handshake** with `openssl s_client -dtls1_2 -connect 172.31.23.74:55888` using the same
     suites (`-cipher 'ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-AES256-GCM-SHA384:...'`) or GnuTLS
     `gnutls-cli --udp`. Proves the DTLS session establishes with a self-signed server cert and that
     the SG allows the handshake both ways. Cert verification should be off (self-signed).
  3. **Application data**: after the handshake, send VITA-49-shaped datagrams (28-byte header +
     CADU filler, as our canary already builds) as DTLS application data with a small program
     (pyOpenSSL `SSL.DTLS_CLIENT_METHOD` or a C OpenSSL client) and check they arrive on
     `127.0.0.1:50000` and in the listener. **Caveat [unknown]**: if DDX expects a DDX-specific
     framing/control exchange from its peer on the WAN side (it is a product with a "stream
     direction WAN to LAN" model), a plain DTLS client may be accepted at handshake level but its
     data dropped; that would itself be a finding, and would call for a second DDX acting as a
     sender (an `isUplink: true` stream), which is **[unknown]** and not documented.
- **Plain-UDP injection into 127.0.0.1:50000** (SSM Run Command on the instance): replaces the
  old network canary for everything after DDX: listener, raw tee, finish script, CADU upload,
  Batch aggregation, strict zero-RDR check. This keeps today's dry-run value.
- Lambda cannot do (2)/(3) easily (no DTLS in the Python runtime; OpenSSL CLI would need a
  container image or layer). A short-lived instance/one-shot SSM command in the receiver SG is
  simpler and uses the real SG.

### 7.2 Deviations that will remain after the best dry run
| # | Deviation | Validation |
|---|---|---|
| 1 | No real Ground Station peer: handshake done by OpenSSL/GnuTLS, not by Ground Station's client. | ClientHello replay of the real packet (7.1-1), cipher/version copied from the real capture. Residual risk: GS client may use client auth / pinned cert / extensions we do not see until the ServerHello stage. |
| 2 | Application framing inside DTLS unknown (7.1-3). | AMI inspection (scripts/config) + AWS documentation; otherwise accepted risk. |
| 3 | Payload is synthetic, not real VITA-49 Extension / CADU. | Raw tee captures the first real datagrams; layout compared with the onboarding document; header-length logic taken from AWS ref-code. |
| 4 | eu-north-1 -> eu-central-1 cross-region transport and the GS-created ENI path (SG on that ENI) not exercised. | Same as contact #9, which succeeded up to the ClientHello (network leg proven). |
| 5 | DDX behaviour under real rate (tens of Mbit/s for ~12 min) not exercised. | Optional: inject a rate-limited UDP stream into `lo:50000`; compare with the 28 MB class of volume. Not a DDX test, only listener+disk. |
| 6 | Real contact timing (EC2 start + DDX boot + stream ready within the 600 s pre-pass). | Measured in the dry run from stopped state with the real `receiver_arm` Lambda and the PREPASS-equivalent test event. This one is fully testable. |
| 7 | IAM for DDX first boot (S3 download) in the real principal. | Real instance profile used (no admin credentials), dry run from stopped state. |

A contact cost reduction idea [unverified]: `ReserveContact` takes explicit `startTime`/`endTime`
(https://docs.aws.amazon.com/ground-station/latest/APIReference/API_ReserveContact.html). If a
sub-window of an offered contact can be reserved down to the 180 s minimum viable duration, a
confirmation contact would cost roughly 30 USD instead of the 105-130 USD of a full pass at
Stockholm 1 ($10/min). Needs a check with `list-contacts` + one test reservation attempt.

## 8. Unknowns (ranked by impact)

1. Does the DDX LAN output equal the VITA-49.2 AWS Uncoded Frame Data layout used in the EOS ref-code
   (header 4/8/12 variable) and our 28-byte assumption? (onboarding doc `docs/DIGITAL_TWIN_ONBOARDING_REQUEST.md`
   does not contain it; the raw tee will answer after the first real data.)
2. Does a non-DDX DTLS client (OpenSSL) get application data through DDX? (dry-run depth)
3. DDX first-boot dependencies: S3 bucket, IAM needed, network egress; DDX auto-start on boot and
   reuse of the saved stream after stop/start.
4. NIC naming on the AL2023 DDX AMI (`eth1` vs `ens6`), and whether a hot/cold attached ENI at boot
   changes it.
5. Whether SSM agent is preinstalled and registers with our role (our arm path depends on SSM).
6. DDX log paths and a machine-readable stream health/stat endpoint (for `sync_receiver_arm.sh` and
   `finish.sh` evidence).
7. DDX CPU/RAM floor; `c6i.xlarge` believed sufficient.
8. Licence/fee terms for DDX beyond the AWS service terms.
9. SG egress sufficiency for DTLS replies (expected fine because stateful).
10. DDX behaviour on an interrupted stream (GS reconnect after loss), relevant for the post-pass logic.

## 9. Proposed target design

```
 Stockholm 1 (eu-north-1)                                    eu-central-1, default VPC subnet
 +-----------------------+   DTLS 1.2 (self-signed)   +------------------------------------------+
 | GS antenna + demod/   |  over GS-managed ENI       | Receiver EC2 c6i.xlarge                  |
 | decode (QPSK, Viterbi,|  (SG = receiver SG)        |  AMI groundstation-al2023-ddx2.6.2-ami-* |
 | NRZ-M)                | =========================> |                                          |
 +-----------------------+   UDP 55888 -> 172.31.23.74|  eth1 (ENI 172.31.23.74, REL-6)          |
                                                      |    |                                     |
                                                      |    v  DDX (systemd rtlogic-ddx)          |
                                                      |  stream "Downlink": WAN eth1:55888       |
                                                      |        -> LAN lo:50000   (DTLS ends here)|
                                                      |    |                                     |
                                                      |    v  UDP 127.0.0.1:50000, VITA-49.2     |
                                                      |  sync_receiver_listen.py (armed by SSM)  |
                                                      |    -> combined.cadu + raw_capture.bin    |
                                                      |  eth0 + EIP: SSM, S3, DDX first boot     |
                                                      +--------------------|---------------------+
                                                                           | sync_receiver_finish.sh (SSM)
                                                                           v
        PREPASS -> receiver_arm Lambda (start + SSM arm incl. DDX health) ... COMPLETED -> state machine
                                                                           v
   s3://groundstation-noaa20-sync-output-.../contacts/<date>/<contact>/{cadu,raw,logs, + ddx evidence}
                                   -> shared aggregation Batch job (RT-STPS PN_ENCODED=true, CSPP, viz)
```

Principles kept: converge at the first common artifact (CADU in S3), mutualise the rest; instance
still stopped between contacts; ENI/IP stable; EventBridge/state machine shape unchanged.

## 10. Recommended next steps (ranked)

1. **Decide the AMI inspection (section 6)**, about 30-45 min and under 0.20 USD; it closes unknowns
   1, 3-6 and informs everything below. Do not launch before the user agrees.
2. **Write the spec/design for the DDX receiver** (`.kiro/specs/`): variables `ddx_ami_id` (pinned),
   `receiver_wan_port` (55888) and `receiver_lan_port` (50000); UserData per AWS template; instance
   replacement; role changes; terraform changes via the `terraform` subagent (plan-only), orchestrator
   applies with explicit agreement; no change to DFEG/ENI.
3. **Adapt scripts/Lambda** (python subagents): listener to `127.0.0.1:50000` with variable VITA-49
   header handling (and keep `--raw-passthrough`/`--raw-tee`), arm script with DDX health gate,
   finish script uploading DDX evidence on every outcome (also closes the "evidence on FAILED"
   open item), `receiver_arm` env split, tests updated in the same change.
4. **Build the dry run plan** (7.1 levels 1-3 + SSM injection + measured stopped-start timing) and
   write the deviation list into the contact entry BEFORE running; extend `docs/SYNC_DRY_RUN.md`.
5. **Rebuild the receiver** (replace instance, same ENI) in a window with no booked contact; run the
   dry run from the stopped state with the real Lambda and the real role.
6. **Only then book** a confirmation contact; explore the shortened-window reservation to cut cost.
7. Update `docs/LESSONS_SYNC_FIRST_CONTACTS.md` fault 5 (DTLS 1.2 correction, DDX details,
   fix status) and `.kiro/skills/aws-ground-station/` with the verified facts above (continuous
   learning rule) once the fix is validated.

## Sources
- https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.ec2-configuration.html
- https://docs.aws.amazon.com/ground-station/latest/ug/examples.pbs-dataflow-endpoint-demod-decode.html
- https://docs.aws.amazon.com/ground-station/latest/ug/troubleshooting-contact.html
- https://docs.aws.amazon.com/ground-station/latest/ug/security.encryption-during-transit.html
- https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.vpc-configuration.html
- https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.html (data plane interfaces)
- https://docs.aws.amazon.com/ground-station/latest/ug/dataflows.cross-region-data-delivery.html
- https://docs.aws.amazon.com/ground-station/latest/APIReference/API_ReserveContact.html
- `s3://groundstation-cloudformation-templates-eu-central-1/AquaSnppJpss.yml` (read with account credentials)
- https://github.com/awslabs/aws-groundstation-eos-pipeline (README, `python/awsgs.py`, `python/receivedata.py`, `bash/start-data-capture.sh`)
- Repo: `infra/modules/sync_pipeline/ec2.tf`, `scripts/sync_receiver_{arm.sh,finish.sh,listen.py}`,
  `lambdas/receiver_arm/handler.py`, `lambdas/network_canary/handler.py`, `docs/SYNC_DRY_RUN.md`,
  `docs/LESSONS_SYNC_FIRST_CONTACTS.md`, `docs/CONTACTS.md` (branch `docs/contact9-dtls-outcome`),
  `.kiro/skills/aws-ground-station/references/sync-and-digital-twin.md`.
- AWS account reads (read-only): `ec2 describe-images` (owner 575398917104), `describe-instances`
  i-06a51f5b29e26aeaa, S3 get of `raw_capture.bin` (temp copy deleted).

Content from AWS documentation and the sample repo was paraphrased; short configuration snippets
are quoted from the AWS-published templates as examples.

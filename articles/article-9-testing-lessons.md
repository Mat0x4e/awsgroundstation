# Testing a Paid Contact Before It Happens: Dry Runs, Canaries and What They Missed

A satellite contact cannot be repeated on demand. A contact at Stockholm 1 costs about $10 per minute, so a failed pass costs roughly $110-130, and the first two synchronous contacts failed. Contact 8 failed on configuration faults that a dry run had not seen. Contact 9 failed on a design fault that a dry run could not see. This article records what each contact showed, the resulting testing rules, the techniques that exercise the receiver without a satellite, the cutover findings, and what no test reaches before a paid contact.

This is Part 9. [Part 7](./article-7-well-architected.md) covers the architecture principles and [Part 8](./article-8-synchronous-reception.md) the synchronous path under test.

## Two failed contacts

| | Contact 8 (2026-11-22) | Contact 9 (2026-11-26) |
|---|---|---|
| Visibility | about 11 min, 74 deg max elevation | about 12 min, 80 deg max elevation |
| Cost estimate | ~$110-130 | ~$120-130 |
| Result | `FAILED`, no data | `FAILED`, no frames |
| Error message | missing permissions for network interfaces | empty |
| Cause | three configuration faults | missing session layer (design fault) |
| Caught by | contact error, CloudTrail, instance state reason | raw capture on the receiver |

Contact 8 exposed three independent faults. The role of the dataflow endpoint group had no EC2 network interface permissions. The receiver could not start, because its root volume is encrypted with a customer-managed key and the Lambda role could not create the KMS grant that EC2 needs. The security group followed the Ground Station agent pattern, not the dataflow endpoint pattern. The third fault was found afterwards, while reading the AWS network guide to prepare the next dry run.

Contact 9 confirmed the three fixes live: the endpoint interface was created, the receiver started, and 946 packets arrived at about one per second. Every packet was a DTLS 1.2 ClientHello. The receiver ran a plain UDP socket and never answered, so no frames were sent. AWS does not document whether failed contacts are billed; Cost Explorer showed no charge for contact 8, and contact 9 was not yet visible.

## Rule 1: a dry run mirrors live conditions

The dry run before contact 8 started the receiver with operator credentials. Operator credentials have KMS access, so the Lambda's missing permission was invisible. The project rule that followed has three parts:

- A dry run uses the same triggers, the same principals, the same starting state (instance stopped) and the same network path as the live contact.
- Every deviation is listed before the run, with the way it is validated otherwise.
- A deviation with no validation is stated to the user as a risk before booking.

The rebuilt receiver's table is the reference. Its last column is the part that matters.

| Deviation from live | Validated by | Residual |
|---|---|---|
| No Ground Station peer; DTLS probed with a replayed ClientHello | replay from the receiver subnet | full handshake, client behaviour |
| No DDX framing inside DTLS | none available | what DDX emits |
| Synthetic VITA-49 injected locally | flag variants, AWS reference formula | real layout |
| Events as direct invocations | input shape derived from the rule, `test-event-pattern` | none material |
| Real principals, role, KMS, security group, start state | identical to live | none |

The first three rows are the ceiling of the method: the receiver is shown ready and the chain behind DDX working, not that Ground Station and DDX will agree.

![Dry run harness](./diagrams/out/article-9-dry-run-harness.png)

**Fig 1** - The harness. The real `receiver_arm` Lambda starts the receiver with its production role, the canary replays a recorded handshake, Run Command injects datagrams at the loopback port, and the real finish state machine uploads evidence and runs aggregation.

## Techniques without a satellite

**Network canary.** A temporary Lambda in the receiver subnet, with the receiver's security group, sends datagrams to the receiver. In plain UDP mode, 100 datagrams of 1000 bytes produced 100 received packets and a 100000-byte raw capture. With the `vita49` option the extracted frame file matched the expected 97200 payload bytes, with no loss.

**DTLS replay.** The plain canary could not detect contact 9's fault, because it never spoke DTLS. The `dtls_replay` mode sends the recorded 143-byte ClientHello and classifies the reply: a HelloVerifyRequest or ServerHello passes, silence or any other reply fails. The replay is stateless on the DDX side.

**Loopback injection.** DDX forwards decrypted datagrams to a loopback port. A sender script injects VITA-49 variants there: different header flags, a trailer, a context packet, a truncated packet. The listener binds only the loopback address and never the WAN port or the wildcard address, so it cannot shadow the endpoint application.

**IAM policy simulation.** Ground Station creates its interface only at contact time, so the role was checked with `simulate-principal-policy` for the seven EC2 actions, and the Lambda role with `simulate-custom-policy` for the KMS actions. The simulator evaluates identity policies only, not the key policy and not runtime success; the KMS path was proven live.

**Revert-checked unit tests.** Every test must fail if the code it covers is reverted. The task list names a revert check per component: parser, contact switching, health checks, finish order, tag-before-start ordering, canary classification.

## Findings the cutover added

The rebuilt receiver was applied on 2026-12-11. Three findings surfaced that unit tests had not.

| Finding | Symptom | Fix |
|---|---|---|
| F1 DDX REST shape | provisioning failed at readback | parse the attribute model; fixture captured from the real system |
| F2 EIP association | `InvalidInstanceID` on instance replacement | separate association resource |
| F3 networkd ordering | health check C6 found a default route on `eth1` | drop-in renamed to sort after the generated file |

F1 is a fixture lesson. The fixture had been written from the shape of the configuration that feeds the API, so the tests proved agreement with an assumption. A fixture for an external API is now captured from the real system and committed verbatim, and failure cases are mutations of it.

F2 and F3 are ordering problems: an address re-associated with the terminated instance, and a drop-in file that sorted before the generated network file and lost to it. Both are invisible to schema validation and appear only on a real apply and a real boot. Measured at cutover: provisioning took about 64 seconds and the listener was ready at about 69 seconds of uptime.

## Stale state

The first attempt of the 2026-11-23 dry run aborted at no contact cost. The start check read `stopped` with the previous failure's reason 91 ms after `StartInstances`, while the instance then started normally. The unit test had encoded the same assumption. The check now fails only after a transition out of `stopped` or a grace period. A stale state reason is not evidence of a current failure.

## Phrase the risk at the right level

Before contact 9 the accepted risk read "real packet format unverified". The broader assumption was "real protocol unverified", and the narrow wording hid the missing DTLS layer. Each accepted risk is now written as the widest assumption it rests on, and the provider's customer-side requirements (role, security group pattern, endpoint software, image) are read before the custom part is designed. The role, security group and DTLS faults are all stated in the AWS user guide.

## What cannot be validated before a paid contact

- Ground Station's behaviour as a DTLS client beyond the first handshake message.
- The bytes DDX emits for real data, and so the real VITA-49 layout.
- The transport from the Stockholm antenna to the receiver region.
- CSPP and visualization on synchronous data, which need real frames.
- Real data rates and burstiness, only partly covered by an optional rate-limited injection.

Each is stated before booking; a miss costs one contact.

## Status

Two contacts have failed and none has delivered a frame. The rebuilt receiver is applied; its dry run is pending, and the rows above remain unvalidated until a real contact. No result in this article demonstrates a working synchronous pass.

## Sources in the repository

- `docs/LESSONS_SYNC_FIRST_CONTACTS.md`
- `docs/SYNC_DRY_RUN.md` (deviation table, run log)
- `docs/CONTACTS.md` (contacts 8 and 9)
- `.kiro/specs/sync-receiver-ddx/tasks.md` (cutover findings, decisions on the spec gaps)
- `.kiro/specs/sync-receiver-ddx/design.md` (section 9, properties P1-P5)
- `.kiro/steering/aws-knowledge.md` (stale state, DTLS, fixtures)
- `articles/diagrams/article-9-dry-run-harness.yaml`

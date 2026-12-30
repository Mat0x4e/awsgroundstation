# Documentation backlog: alarm hardening and drift-check fix (applied 2026-12-29)

Applied from branch `chore/alarm-ok-actions` (plan 0 add / 6 change / 0 destroy, re-plan No changes):
- OK actions on 4 alarms (viirs products-written-zero, viirs render-failed, aggregation opt-drift, sync receiver opt-drift).
- The two hourly alarms: period 3600 -> 300, same Metrics Insights query.
- Both SSM drift-check documents: IMDSv2 token, empty-value guard, `InstanceId=$INSTANCE_ID`.
Status legend: [ ] to do, [x] done.

## Facts to record (measured)
- Live firing test 1 (2026-12-22, period 3600): fired in ~80 s, recovered ~3 h later (17:09Z).
- Live firing test 2 (2026-12-29, period 300, contact id alarmtest-live2-202612291521): zero #1 at 15:21:53Z ->
  products-written-zero ALARM at 15:22:33Z (40 s), render-failed ALARM at 15:23:01Z (68 s), SNS action executed on both.
  Zero #2 at 15:31:25Z (T0+10 min, contact id ...-b), while red: NO new notification. Recovery to OK: OK actions
  executed at 15:47:01Z (products-written-zero) and 15:47:33Z (render-failed), about 25 min after zero #1 and about
  16 min after zero #2 reset the evaluation window. OK emails received. Zero #3 hours later (after full recovery):
  ALARM in about 1 min, SNS action executed; alarms self-recovered about 25 min later with OK emails.
- Drift check (sync receiver, real cold start `dryrun-alarms-drift1`, 2026-12-29 15:23Z): State Manager association
  ran by itself at 15:24:28Z, command fb209ef4-03a7-4432-b173-0b8ac2625046 status Success, output "Receiver scripts,
  units and saved stream intact -- no drift", OptDriftDetected datapoint 0.0 at 15:24Z, alarm OK. First successful run
  ever; the six earlier runs (2026-12-11 .. 2026-12-18) all Failed (IMDS call without token -> empty region ->
  `Invalid endpoint: https://monitoring..amazonaws.com`).
- NOT proven: the aggregation instance's drift check (no command history ever; the instance was not started for this
  test). Prove at its next start (async pass) or by an explicit start.

## Lessons (steering `.kiro/steering/aws-knowledge.md`, symptom / incorrect / correct)
- [x] SSM documents on instances with `http_tokens = required`: curl to IMDS needs a token (PUT /latest/api/token then
      `X-aws-ec2-metadata-token`); without it INSTANCE_ID and REGION are empty, and a script that only checks its own
      result prints success then fails on the publish. Guard empty values and exit non-zero.
- [x] State Manager "Success" is vacuous when the instance is stopped (empty execution, `ResourceCountByStatus: {}`);
      judge by `list-command-invocations` and by the published datapoint, not by the association status.
- [x] CloudWatch alarm evaluation range: an alarm evaluates MORE datapoints than EvaluationPeriods; a real datapoint in
      the range keeps being evaluated, so recovery of a sparse metric lags (period 3600 -> ~3 h; measured). Use a short
      period for sparse once-per-event metrics; a second event inside the red window raises no new notification
      (alarms act on state changes).
- [x] Add an OK action to alarms whose recovery matters; otherwise the owner sees red for hours with no signal.

## Runbook and operations
- [x] `docs/OPERATOR_RUNBOOK.md`: alarm inventory (OK actions, period 300 for the two render alarms, drift alarms unchanged
      at 86400 s with Maximum/notBreaching, recovery time measured, silent second failure window, the drift-check proof
      procedure: cold start, `list-command-invocations`, datapoint), update the blind-spots paragraph written in
      PR #50/#51 ("about 3 h" is the OLD behaviour at period 3600).
- [x] `docs/CONTACTS.md`: dated record (alarm change applied, live test 2, drift check first success). Fix the 12-22/12-23
      note: recovery was 3 h at period 3600; now measured <fill in> at period 300.
- [x] `docs/ARCHITECTURE.md` alarm verification paragraph and `docs/reviews/REVIEW_SOLUTIONS_ARCHITECT.md` alarm status
      sentence: OK actions now exist; hourly alarms detect in ~1 min and recover in <fill in>.
- [x] `.agents/tasks/metricdims/alarm-design.md` decision (c) (period 3600 reasoning) is superseded: note the change.
- [ ] Module comments: `infra/modules/viirs_visualization/monitoring.tf` comment blocks that say period 3600 / detection
      up to 60 min; `sdr_pipeline` and `sync_pipeline` drift alarm comments (the check now works). Comments only.

## Articles
- [x] Article 9 (testing lessons): add a case "the check that printed success and failed on its next line" (IMDSv2,
      empty region, six failed runs unseen because nothing alerted: the alarm watched a metric the check could not
      publish) and the evaluation-range lesson; keep the owner rule (no pass-as-event, examples tagged).
- [x] Article 7: operational-excellence paragraph only if it claims alarm recovery or drift detection works.

## Open decisions
- [ ] Aggregation drift check proof (see above).
- [ ] Optional: OK actions and period review for the remaining alarms (SFN failures, Lambda errors, granules failed).

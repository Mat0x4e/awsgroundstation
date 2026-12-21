# PR: chore/checkov-findings
Compare link: https://github.com/Mat0x4e/awsgroundstation/compare/main...chore/checkov-findings
Plan file for owner review: `$env:TEMP\checkov2.tfplan` (not an `.approved` name; re-plan to `$env:TEMP\<name>.approved.tfplan` before any apply). Not applied.
## Title
chore(infra): fix canary variable text and Checkov findings (89 -> 0 failed)
## Description
### Summary
- Canary variable description now names the endpoint security group, not the receiver security group (text only, no logic change).
- Checkov: 89 failures down to 0. Many were existing `# checkov:skip` comments placed above the resource block, where Checkov ignores them. They are now inside the block.
- FIX (in place, no replacement):
  - CKV_AWS_158: KMS key on 5 log groups (contact_scheduler, observability, aggregation_trigger, receiver_arm, network_canary) via a new `kms_key_arn` variable. The wrong network_canary skip was removed.
  - CKV_AWS_300: abort incomplete multipart upload (7 days) on the s3_delivery reception and logging buckets.
  - CKV_AWS_36: CloudTrail log file validation enabled.
  - CKV2_AWS_61: new lifecycle rule on the CloudTrail bucket (abort multipart only, audit logs never expire).
  - processing_pipeline output bucket: versioning and lifecycle (CKV_AWS_21, CKV2_AWS_61) and a data_processor log group KMS key. The module is disabled by default, so these are not in the plan.
  - CKV_AWS_67: `is_multi_region_trail = true` on `module.security.aws_cloudtrail.groundstation` (owner decision 2026-12-18).
- SKIP (justified, ASCII, inside the block): single-region buckets (CKV_AWS_144), no S3 notifications (CKV2_AWS_62), log-delivery bucket encryption, versioning and expiry, log retention (CKV_AWS_338), reserved concurrency (CKV_AWS_115), Lambda env var encryption (CKV_AWS_173), X-Ray (CKV_AWS_50), EBS optimized (CKV_AWS_135), EIP association (CKV2_AWS_19), mutable ECR tags (CKV_AWS_51), privileged docker build (CKV_AWS_316). Added by the owner decisions of 2026-12-18: see DECISION below.
### Tested / verified
- Checkov on `infra/` (worktree): Passed 658, Failed 0, Skipped 99. Needs `PYTHONUTF8=1` on this Windows box (first run crashed with a cp1252 UnicodeDecodeError).
- `terraform validate`: success. `terraform fmt -check -recursive`: clean (run on the final tree).
- `terraform plan`: 0 to add, 1 to change, 0 to destroy. The only change is `module.security.aws_cloudtrail.groundstation`, in place, `is_multi_region_trail` false -> true. No other diff, so live state matches the branch. Plan file: `$env:TEMP\checkov2.tfplan`. Not applied.
- Policy check for the multi-region trail: no policy change needed. The bucket policy grants the `cloudtrail.amazonaws.com` service principal `GetBucketAcl` and `PutObject` on `AWSLogs/<account>/*` with no region or `aws:SourceArn` condition. The KMS key policy lets the same principal use the key, also without a region condition. `include_global_service_events` is unchanged.
- pytest: full suite is slow; the run seen so far showed failures at about 28% (12 F), not yet attributed. Known failure: `tests/test_slidedeck.py::test_qa_render_writes_pngs_and_leaves_no_powerpoint_process` (AttributeError in `slidedeck/_common.py:92`, subprocess output encoding), outside the files this branch touches. `test_terraform_ascii.py` and `test_inline_buildspec_yaml.py` are the tests relevant to this branch.
- Earlier plan (before the owner decisions): 1 to add, 8 to change (5 log group `kms_key_id`, 2 s3_delivery lifecycle, CloudTrail log file validation, new CloudTrail bucket lifecycle). Not applied.
- Not checked against the live key: the `AllowCloudWatchLogsEncryption` statement in the KMS key policy. The plan does not change the policy, so it must already be applied, otherwise the log group KMS association fails at apply.
- Nothing applied.
### DECISION: decided (owner, 2026-12-18)
| Check | Resource | Outcome |
|---|---|---|
| CKV_AWS_116 (DLQ) x5 | contact_scheduler, data_processor, aggregation_trigger, receiver_arm, viirs_orchestrator | Skip with justification (error alarms already exist) |
| CKV_AWS_117 (VPC) x5 | same 5 Lambdas | Skip with justification |
| CKV_AWS_272 (code signing) x5 | same 5 Lambdas | Skip with justification |
| CKV_AWS_18 | processing_pipeline output bucket, security cloudtrail bucket | Skip with justification on both buckets |
| CKV_AWS_67 | security cloudtrail | FIX: `is_multi_region_trail = true` (in-place change, behaviour and cost change accepted) |
| CKV_AWS_252 | security cloudtrail | Skip with justification |
| CKV2_AWS_10 | security cloudtrail | Skip with justification |

Commits: `e9dcf16` (skips, comments only, 6 `.tf` files) and `1227b9c` (CKV_AWS_67 fix).

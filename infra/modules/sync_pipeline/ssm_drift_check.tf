# ssm_drift_check.tf - SSM State Manager association for drift detection on the
# synchronous receiver EC2 instance (Requirement 5, OE-2, acceptance criterion 5.2).
# Mirror of infra/modules/sdr_pipeline/ssm_drift_check.tf scoped to the receiver's
# critical paths and the SyncPipeline namespace.
#
# The receiver no longer carries RT-STPS: RT-STPS runs in the shared Batch aggregation
# job (architecture principle: sync and async converge at the frame capture in S3).
# The receiver runs the AWS DDX plus our listener service; its runtime scripts are pulled
# from S3 into /opt/scripts at boot (s3.tf), its units and its saved DDX stream are written
# by sync_receiver_provision.sh. This check asserts all of that is still in place.
#
# SCOPING DECISION: drift-DETECTION only. Full reconstruction is DEFERRED - same
# rationale as the sdr_pipeline module. See sdr_pipeline/ssm_drift_check.tf.
###############################################################################
# SSM Command Document - receiver drift check
###############################################################################
# Checks:
#   /opt/scripts/sync_receiver_{provision,finish,health}.sh - executable
#   /opt/scripts/sync_receiver_{listen,inject}.py           - present
#   (sync_receiver_arm.sh is gone: nothing is armed per contact)
#   systemd units sync-receiver-install-scripts, sync-receiver-verify-manifest,
#     sync-receiver-listener: unit file present and enabled
#   rtlogic-ddx (the AMI's DDX service): enabled
#   saved stream /opt/aws/groundstation/customer_stream_config.json: names the
#     dataflow device and the WAN and LAN ports of this module's variables
#
# On any drift: emits OptDriftDetected=1 to CloudWatch (namespace SyncPipeline,
# dimension InstanceId), prints what drifted, exits 1.
# On none: emits OptDriftDetected=0 and exits 0.
resource "aws_ssm_document" "opt_drift_check" {
  name            = "${var.project_name}-sync-opt-drift-check"
  document_type   = "Command"
  document_format = "JSON"
  content = jsonencode({
    schemaVersion = "2.2"
    description   = "Drift detection for the sync receiver EC2 instance: asserts the /opt/scripts set, the three sync-receiver systemd units, rtlogic-ddx enabled and the saved DDX stream device and ports. Emits OptDriftDetected=1 to CloudWatch (SyncPipeline) on drift; 0 on OK."
    mainSteps = [
      {
        action = "aws:runShellScript"
        name   = "checkOptPaths"
        inputs = {
          runCommand = [
            "#!/bin/bash",
            "set -uo pipefail",
            "# IMDSv2 is required on this instance: get a session token first (a tokenless curl returns 401 and an empty value)",
            "TOKEN=$(curl -s -X PUT http://169.254.169.254/latest/api/token -H \"X-aws-ec2-metadata-token-ttl-seconds: 60\")",
            "INSTANCE_ID=$(curl -s -H \"X-aws-ec2-metadata-token: $TOKEN\" http://169.254.169.254/latest/meta-data/instance-id)",
            "REGION=$(curl -s -H \"X-aws-ec2-metadata-token: $TOKEN\" http://169.254.169.254/latest/meta-data/placement/region)",
            "if [ -z \"$INSTANCE_ID\" ] || [ -z \"$REGION\" ]; then",
            "  echo \"ERROR: could not read instance-id or region from IMDS (INSTANCE_ID=[$INSTANCE_ID] REGION=[$REGION]); drift check not run, no metric published\" >&2",
            "  exit 2",
            "fi",
            "NAMESPACE=\"SyncPipeline\"",
            "MISSING=\"\"",
            "",
            "# Scripts run directly (SSM, systemd) must exist and be executable",
            "for f in /opt/scripts/sync_receiver_provision.sh /opt/scripts/sync_receiver_finish.sh /opt/scripts/sync_receiver_health.sh; do",
            "  if [ ! -x \"$f\" ]; then MISSING=\"$MISSING $f\"; fi",
            "done",
            "",
            "# Python scripts must be present",
            "for f in /opt/scripts/sync_receiver_listen.py /opt/scripts/sync_receiver_inject.py; do",
            "  if [ ! -f \"$f\" ]; then MISSING=\"$MISSING $f\"; fi",
            "done",
            "",
            "# The three sync-receiver units: present and enabled",
            "for u in sync-receiver-install-scripts sync-receiver-verify-manifest sync-receiver-listener; do",
            "  if [ ! -f \"/etc/systemd/system/$u.service\" ]; then MISSING=\"$MISSING unit-file:$u\"; fi",
            "  if [ \"$(systemctl is-enabled \"$u.service\" 2>/dev/null)\" != \"enabled\" ]; then MISSING=\"$MISSING not-enabled:$u\"; fi",
            "done",
            "",
            "# The AMI's DDX service must start at boot",
            "if [ \"$(systemctl is-enabled rtlogic-ddx.service 2>/dev/null)\" != \"enabled\" ]; then MISSING=\"$MISSING not-enabled:rtlogic-ddx\"; fi",
            "",
            "# Saved DDX stream: dataflow device and both ports",
            "STREAM=/opt/aws/groundstation/customer_stream_config.json",
            "if [ ! -f \"$STREAM\" ]; then",
            "  MISSING=\"$MISSING $STREAM\"",
            "else",
            "  grep -Eq '\"wanConfigDevice\": *\"${var.receiver_dataflow_device}\"' \"$STREAM\" || MISSING=\"$MISSING stream-device\"",
            "  grep -Eq '\"wanConfigPort\": *${var.receiver_wan_port}[^0-9]' \"$STREAM\" || MISSING=\"$MISSING stream-wan-port\"",
            "  grep -Eq '\"lanConfigPort\": *${var.receiver_lan_port}[^0-9]' \"$STREAM\" || MISSING=\"$MISSING stream-lan-port\"",
            "fi",
            "",
            "if [ -n \"$MISSING\" ]; then",
            "  echo \"DRIFT DETECTED -- missing, not executable, not enabled or wrong:$MISSING\"",
            "  aws cloudwatch put-metric-data --namespace \"$NAMESPACE\" --metric-name OptDriftDetected --value 1 --unit Count --dimensions \"InstanceId=$INSTANCE_ID\" --region \"$REGION\"",
            "  exit 1",
            "fi",
            "",
            "echo \"Receiver scripts, units and saved stream intact -- no drift\"",
            "aws cloudwatch put-metric-data --namespace \"$NAMESPACE\" --metric-name OptDriftDetected --value 0 --unit Count --dimensions \"InstanceId=$INSTANCE_ID\" --region \"$REGION\""
          ]
        }
      }
    ]
  })
  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-opt-drift-check"
    Service = "sync-pipeline"
  })
}
###############################################################################
# SSM State Manager Association — daily drift check on the receiver instance
###############################################################################
# The receiver instance is normally STOPPED between passes. The association runs
# on each start — which is triggered by the receiver_arm Lambda during PREPASS —
# so any drift is visible before AOS, when there is still time to intervene.
#
# apply_only_at_cron_interval is not set: not supported for rate() expressions.
# The initial-run attempt on association creation is harmless while the instance
# is stopped (SSM silently defers execution when the agent is offline).

resource "aws_ssm_association" "opt_drift_check" {
  name             = aws_ssm_document.opt_drift_check.name
  association_name = "${var.project_name}-sync-opt-drift-check"

  targets {
    key    = "InstanceIds"
    values = [aws_instance.receiver.id]
  }

  # Run once per day; silently deferred when the receiver is stopped (most of
  # the time). Executes on the next start, which is PREPASS — before AOS.
  schedule_expression = "rate(1 day)"

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-opt-drift-check"
    Service = "sync-pipeline"
  })
}

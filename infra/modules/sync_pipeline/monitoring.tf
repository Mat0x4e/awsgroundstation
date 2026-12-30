# monitoring.tf — CloudWatch alarms for the synchronous pipeline's single
# points of failure. There is no S3 buffer in this path (see ec2.tf), so a
# receiver EC2 failure or a missed arm/finish command means the pass is lost
# outright -- these alarms exist to surface that immediately via the shared
# SNS topic (modules/security), and to auto-recover the instance where AWS
# supports it.
#
# DIMENSIONS AND METRICS INSIGHTS (see viirs_visualization/monitoring.tf for the
# full explanation): a plain alarm without dimensions does not see a metric
# published with dimensions. Alarms here are either on dimensionless metrics
# (SFN log-filter metrics: visualization_failed) or name their dimension
# (InstanceId: opt_drift, readiness alarms). The render job's own per-contact
# VisualizationFailed{ContactId} is alarmed in viirs_visualization with a Metrics
# Insights query over SCHEMA(SDRPipeline, ContactId) (MIN/MAX, period 300,
# notBreaching). opt_drift: InstanceId dimension, Maximum > 0, period 86400,
# alarm and OK action, notBreaching. The drift check now works: the SSM document
# gets an IMDSv2 token, refuses to publish on an empty instance-id or region,
# and publishes InstanceId=$INSTANCE_ID. All actions go to SNS
# groundstation-noaa20-demo-contact-notifications. Live firing test of the
# hourly alarms: 2026-12-22 (docs/RUNBOOK.md); the drift alarms were not fired.

###############################################################################
# Receiver EC2 -- status check alarms
###############################################################################

# System status check failures are hardware/host-level and recoverable by
# AWS's stop/start-on-different-hardware automation. Thresholds/periods match
# AWS's documented EC2 auto-recovery alarm pattern.
resource "aws_cloudwatch_metric_alarm" "receiver_system_status_check" {
  alarm_name          = "${var.project_name}-sync-receiver-system-status-check"
  alarm_description   = "Receiver EC2 failed its system status check -- triggers AWS auto-recovery"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 5
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"

  dimensions = {
    InstanceId = aws_instance.receiver.id
  }

  # The instance is normally stopped between passes, so there's no metric
  # data most of the time -- that must not be treated as a breach.
  treat_missing_data = "notBreaching"

  alarm_actions = [
    "arn:aws:automate:${data.aws_region.current.id}:ec2:recover",
    var.sns_topic_arn,
  ]
  ok_actions = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-system-status-check"
    Service = "sync-pipeline"
  })
}

# Instance status check failures are guest-OS-level and not recoverable via
# stop/start automation -- notify only.
resource "aws_cloudwatch_metric_alarm" "receiver_instance_status_check" {
  alarm_name          = "${var.project_name}-sync-receiver-instance-status-check"
  alarm_description   = "Receiver EC2 failed its instance (guest OS) status check"
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_Instance"
  statistic           = "Minimum"
  period              = 60
  evaluation_periods  = 5
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"

  dimensions = {
    InstanceId = aws_instance.receiver.id
  }

  treat_missing_data = "notBreaching"

  alarm_actions = [var.sns_topic_arn]
  ok_actions    = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-instance-status-check"
    Service = "sync-pipeline"
  })
}

###############################################################################
# Receiver Arm Lambda -- errors (e.g. instance never reached running/SSM
# Online within the timing budget, send_command failures)
###############################################################################

resource "aws_cloudwatch_metric_alarm" "receiver_arm_lambda_errors" {
  alarm_name          = "${var.project_name}-sync-receiver-arm-lambda-errors"
  alarm_description   = "Receiver Arm Lambda raised an error -- the receiver may not have been tagged, started or verified before AOS"
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"

  dimensions = {
    FunctionName = aws_lambda_function.receiver_arm.function_name
  }

  treat_missing_data = "notBreaching"

  alarm_actions = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-arm-lambda-errors"
    Service = "sync-pipeline"
  })
}

###############################################################################
# Step Functions -- pipeline execution failures (post-contact processing)
###############################################################################

resource "aws_cloudwatch_metric_alarm" "sync_pipeline_execution_failures" {
  alarm_name          = "${var.project_name}-sync-pipeline-execution-failures"
  alarm_description   = "Sync pipeline Step Functions execution failed"
  namespace           = "AWS/States"
  metric_name         = "ExecutionsFailed"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"

  dimensions = {
    StateMachineArn = aws_sfn_state_machine.sync_pipeline.arn
  }

  treat_missing_data = "notBreaching"

  alarm_actions = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-pipeline-execution-failures"
    Service = "sync-pipeline"
  })
}

###############################################################################
# Step Functions -- execution timeouts. A budget overrun is reported as
# ExecutionsTimedOut and bypasses every Catch block, so the SNS notification
# from AggregationFailure/ReceiverFailure never fires; this alarm is the only
# signal for it.
###############################################################################

resource "aws_cloudwatch_metric_alarm" "sync_pipeline_execution_timeouts" {
  alarm_name          = "${var.project_name}-sync-pipeline-execution-timeouts"
  alarm_description   = "Sync pipeline Step Functions execution timed out (Catch/SNS paths are skipped on timeout)"
  namespace           = "AWS/States"
  metric_name         = "ExecutionsTimedOut"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"

  dimensions = {
    StateMachineArn = aws_sfn_state_machine.sync_pipeline.arn
  }

  treat_missing_data = "notBreaching"

  alarm_actions = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-pipeline-execution-timeouts"
    Service = "sync-pipeline"
  })
}

###############################################################################
# Task 6.1 (mirror) — /opt/* drift detected on sync receiver EC2 (R5-AC2, OE-2)
#
# Mirror of sdr_pipeline/monitoring.tf's opt_drift alarm. The SSM association in
# ssm_drift_check.tf emits OptDriftDetected=1 (namespace SyncPipeline) when
# a receiver script, systemd unit or the saved DDX stream drifted (see ssm_drift_check.tf).
#
# The receiver is normally stopped between passes. treat_missing_data=notBreaching
# means no data during stopped periods is not treated as drift. Period 86400,
# Maximum, alarm and OK action. The check uses an IMDSv2 token, an empty-value
# guard and InstanceId=$INSTANCE_ID.
###############################################################################

# 2026-12-21 (fix/metric-dimensions): dimensions already correct (InstanceId). The bug was in the SSM document, which published Name=InstanceId,Value=<id> (two dimensions named Name and Value); it now publishes InstanceId=<id>. notBreaching kept: a stopped instance runs no check, so missing data is not drift (consequence: drift on an instance that never runs the check is not seen).
resource "aws_cloudwatch_metric_alarm" "opt_drift" {
  alarm_name          = "${var.project_name}-sync-receiver-opt-drift"
  alarm_description   = "Sync receiver drift: /opt/scripts set, sync-receiver units, rtlogic-ddx enablement or the saved DDX stream differ from the provisioned state -- restore (re-run sync_receiver_provision.sh over SSM) before the next pass (OE-2)"
  namespace           = "SyncPipeline"
  metric_name         = "OptDriftDetected"
  statistic           = "Maximum"
  period              = 86400
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"

  dimensions = {
    InstanceId = aws_instance.receiver.id
  }

  # No data during stopped periods is not a breach.
  treat_missing_data = "notBreaching"

  alarm_actions = [var.sns_topic_arn]
  ok_actions    = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-opt-drift"
    Service = "sync-pipeline"
  })
}

###############################################################################
# PREPASS receiver-readiness alarms (REL-5, rebuilt for the DDX receiver)
#
# PREVENTIVE signals, emitted by the receiver_arm Lambda (not by the instance)
# after its health-script verify loop, namespace SyncPipeline, dimension
# InstanceId, value 0 on success and 1 on failure (design 5.5, 5.6):
#   ReceiverReadyFailure  any check failed, or SSM never became Online
#   DdxReadyFailure       DDX service, stream, WAN bind or route pin (C1 to C3, C6)
#   ListenerReadyFailure  listener service or contact id match (C4, C5)
# The split names the cause in the alarm. They fire during PREPASS, before AOS, so
# an operator learns of the failure while there is still time to act -- unlike the
# detective receiver_arm_lambda_errors alarm, which only says the Lambda raised.
#
# The metrics carry the InstanceId dimension, so the alarms must name it too
# (a CloudWatch alarm without dimensions does not match a dimensioned metric). A
# replaced instance changes the id and the alarms follow in the same change.
#
# IAM: the Lambda role holds a namespace-conditioned cloudwatch:PutMetricData
# (lambda.tf, Sid PutMetricDataReadiness).
###############################################################################

resource "aws_cloudwatch_metric_alarm" "receiver_ready_failure" {
  alarm_name          = "${var.project_name}-sync-receiver-ready-failure"
  alarm_description   = "Receiver readiness verify failed during PREPASS (a health check failed or SSM never came Online) -- pass may be lost. See the receiver_arm log for the failed check ids (REL-5)"
  namespace           = "SyncPipeline"
  metric_name         = "ReceiverReadyFailure"
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"

  dimensions = {
    InstanceId = aws_instance.receiver.id
  }

  # The metric is only emitted around PREPASS. No data between passes is not
  # a failure: the receiver is stopped, which is the expected state.
  treat_missing_data = "notBreaching"

  alarm_actions = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-receiver-ready-failure"
    Service = "sync-pipeline"
  })
}

resource "aws_cloudwatch_metric_alarm" "ddx_ready_failure" {
  alarm_name          = "${var.project_name}-sync-ddx-ready-failure"
  alarm_description   = "DDX not ready during PREPASS (service, stream config, WAN bind on the dataflow IP or route pin failed) -- no DTLS session can be accepted"
  namespace           = "SyncPipeline"
  metric_name         = "DdxReadyFailure"
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"

  dimensions = {
    InstanceId = aws_instance.receiver.id
  }

  treat_missing_data = "notBreaching"

  alarm_actions = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-ddx-ready-failure"
    Service = "sync-pipeline"
  })
}

resource "aws_cloudwatch_metric_alarm" "listener_ready_failure" {
  alarm_name          = "${var.project_name}-sync-listener-ready-failure"
  alarm_description   = "Listener service not ready during PREPASS (not bound, no heartbeat, or contact id not propagated from the instance tag) -- frames would not be filed under the contact"
  namespace           = "SyncPipeline"
  metric_name         = "ListenerReadyFailure"
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"

  dimensions = {
    InstanceId = aws_instance.receiver.id
  }

  treat_missing_data = "notBreaching"

  alarm_actions = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-listener-ready-failure"
    Service = "sync-pipeline"
  })
}
###############################################################################
# Swallowed visualization failure (sync mirror of sdr_pipeline)
#
# StartVisualization is best effort (products are already in S3), so its Catch
# routes to NotifyVisualizationFailed, which publishes SNS and continues to
# PipelineSucceeded. This metric filter counts entries into that state in the
# SFN execution log (level=ALL) so a systematic render defect raises an alarm
# instead of hiding behind a green execution.
###############################################################################

resource "aws_cloudwatch_log_metric_filter" "visualization_failed" {
  name           = "${var.project_name}-sync-visualization-failed"
  log_group_name = aws_cloudwatch_log_group.sfn.name

  pattern = "{ $.details.name = \"NotifyVisualizationFailed\" }"

  metric_transformation {
    name          = "VisualizationFailed"
    namespace     = "SyncPipeline"
    value         = "1"
    default_value = 0
  }
}

# 2026-12-21: this alarm watches the dimensionless SFN log-filter metric and works for the Step Functions catch path. It does NOT see the render job's own VisualizationFailed{ContactId} (see viirs_visualization render_failed alarm). Kept unchanged.
resource "aws_cloudwatch_metric_alarm" "visualization_failed" {
  alarm_name          = "${var.project_name}-sync-visualization-failed"
  alarm_description   = "Sync pipeline visualization step took its catch path -- no imagery rendered (products are in S3)"
  namespace           = "SyncPipeline"
  metric_name         = "VisualizationFailed"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"

  treat_missing_data = "notBreaching"

  alarm_actions = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-sync-visualization-failed"
    Service = "sync-pipeline"
  })
}

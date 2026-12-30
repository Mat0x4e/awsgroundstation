# monitoring.tf — CloudWatch alarms for the VIIRS visualization module.
#
# REL-2 / REL-4 target: surface the "degraded-but-green" signal — a contact
# that completed without error at the Step Functions level but produced no
# imagery — before it is silently missed by the ops team.
#
# Satisfies: architecture-refinement spec Task 2.3 (REL-4 acceptance 2.2)
#
# METRICS INSIGHTS ALARM PATTERN (summary; same pattern in sdr_pipeline
# SdrGranulesFailed):
#   - Why: the render scripts publish ProductsWritten and VisualizationFailed in
#     namespace SDRPipeline with a ContactId dimension. A plain alarm (namespace
#     + metric_name, no dimensions) only matches the dimensionless series;
#     CloudWatch does not aggregate across dimension values, so it sees no
#     datapoint and never leaves OK/INSUFFICIENT_DATA.
#   - How: metric_query with a Metrics Insights expression over
#     SCHEMA(SDRPipeline, ContactId), which spans all ContactId series.
#     MIN(ProductsWritten) <= 0 catches a zero from ANY publisher (production or
#     Polar2Grid trial). MAX(VisualizationFailed) > 0 catches a failure from ANY
#     contact. Do not use SUM/AVG: they let a success hide a zero.
#   - Period 300 s, 1 evaluation (same Metrics Insights query as before): both
#     metrics are sparse (one datapoint per render). Detection takes about
#     1 min. The alarm recovers to OK about 15-25 min after the last zero
#     datapoint. (Was period 3600: detection up to 60 min and about 3 h to
#     return to OK, with a silent window for a second failure; see
#     .agents/tasks/alarms/findings.md Q3.) Both alarms have an OK action.
#     A second zero while the alarm is already red raises no new notification:
#     SNS fires on state change only (OK -> ALARM), not on every datapoint.
#   - treat_missing_data = notBreaching: no datapoint is the normal state between
#     passes. Consequence: a job that dies before publishing raises no
#     ProductsWritten alarm (render-failed covers a trapped non-zero exit; a hard
#     kill is covered by neither).
#   - Alarms: groundstation-noaa20-viirs-products-written-zero and
#     groundstation-noaa20-viirs-render-failed. Both notify the SNS topic
#     groundstation-noaa20-demo-contact-notifications (alarm action and OK
#     action, same topic).
#   - Test of the data path: the alarm expression cannot be unit tested, so the
#     publishers are (tests/test_render_entrypoint.py checks the put-metric-data
#     calls, names and values) and the alarms were fired live 2026-12-22 (both
#     hourly alarms fired and notified in about 80 s; see docs/RUNBOOK.md and
#     docs/CONTACTS.md). Re-test after any change to the query, dimension or
#     period by injecting a datapoint with put-metric-data.

###############################################################################
# ProductsWritten == 0 — visualization produced no imagery in a contact window
###############################################################################

# The ProductsWritten metric is emitted by the visualization CodeBuild buildspec's
# post_build phase, after `aws s3 sync` uploads products to S3 (namespace SDRPipeline,
# dimension ContactId, Unit Count).  It therefore reflects the actual uploaded file
# count rather than the (always-empty) products/ prefix at Lambda dispatch time.
#
# DIMENSION DECISION (rewritten 2026-12-21, fix/metric-dimensions):
#   The metric is published per contact with the ContactId dimension (an
#   unbounded set). A plain alarm without dimensions does NOT see dimensioned
#   datapoints (CloudWatch does not aggregate across dimension values for a
#   dimensionless metric), so the earlier alarm could never leave OK. This
#   alarm uses a Metrics Insights query over SCHEMA(SDRPipeline, ContactId),
#   the same pattern as sdr_pipeline SdrGranulesFailed.
#
#   (Before the fix the render scripts also stored the dimensions as "Name" and
#   "Value" instead of "ContactId"; those old series do not match this schema
#   and are ignored.)
#
# WHO PUBLISHES: ProductsWritten for one ContactId comes from the production
#   render job AND, separately, the Polar2Grid trial job (same namespace, same
#   ContactId, same dimension). Both land in the same series, so the query sees
#   one datapoint per publisher per period.
#
# AGGREGATION = MIN over all series in the period (zero-products if ANY
#   publisher wrote 0):
#   - false negatives: none. A production render that wrote 0 is caught even if
#     the trial wrote >0 for the same contact.
#   - false positives: a trial job that wrote 0 (or a contact whose products
#     are legitimately empty) also fires. Accepted: a trial writing nothing is
#     worth a look, and the alarm text says so.
#   If the trial is retired or too noisy, add a distinguishing dimension to the
#   trial publisher and scope the query; do not switch to SUM (SUM would hide a
#   production zero behind a trial success).
#
# PERIOD: 300 s, 1 evaluation. The metric is published ONCE, after the upload,
#   so a datapoint lands in a single bucket regardless of render length. With
#   1 evaluation period a real datapoint in the evaluation range beats the
#   missing-data fill, so the adjacent-empty-bucket concern of the sparse-metric
#   rule does not apply. Detection takes about 1 min; ALARM -> OK follows about
#   15-25 min after the last zero. A second zero while the alarm is red sends
#   no new notification (state change only).
#
# treat_missing_data = "notBreaching": a missing datapoint means no render
#   published in the period (normal between passes). Consequence: a render job
#   that dies BEFORE publishing (crash, OOM, timeout) raises no zero-products
#   alarm; that case is covered by the render-failed alarm below (script trap on
#   non-zero exit) and by the SFN catch-path alarms. A hard kill (SIGKILL, no
#   trap) is covered by neither; the CodeBuild/Batch failure signals are the
#   backstop.

resource "aws_cloudwatch_metric_alarm" "products_written_zero" {
  alarm_name        = "${var.project_name}-viirs-products-written-zero"
  alarm_description = "A VIIRS render (production or Polar2Grid trial) published ProductsWritten = 0 in the evaluation window - imagery generation produced nothing (REL-4)"

  comparison_operator = "LessThanOrEqualToThreshold"
  evaluation_periods  = 1
  threshold           = 0
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "q1"
    label       = "ProductsWrittenMin"
    expression  = "SELECT MIN(ProductsWritten) FROM SCHEMA(SDRPipeline, ContactId)"
    period      = 300
    return_data = true
  }

  alarm_actions = [var.sns_topic_arn]
  ok_actions    = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-viirs-products-written-zero"
    Service = "viirs-visualization"
  })
}

# The render scripts (render_entrypoint.sh, p2g_render.sh) publish
# VisualizationFailed (value 1, ContactId dimension, namespace SDRPipeline) from
# their EXIT trap on a non-zero exit. The dimensionless VisualizationFailed
# alarms in sdr_pipeline and sync_pipeline watch a different series (the SFN
# log metric filter, no dimensions) and cannot see this one. They still work
# for the Step Functions catch path and are kept unchanged. This alarm covers
# the render-job-side signal. Same Metrics Insights pattern, period 300 (sparse
# metric), notBreaching: no datapoint = no render failed.
resource "aws_cloudwatch_metric_alarm" "render_failed" {
  alarm_name        = "${var.project_name}-viirs-render-failed"
  alarm_description = "A VIIRS render job (production or trial) exited non-zero and published VisualizationFailed for a contact - see the render job logs"

  comparison_operator = "GreaterThanThreshold"
  evaluation_periods  = 1
  threshold           = 0
  treat_missing_data  = "notBreaching"

  metric_query {
    id          = "q1"
    label       = "VisualizationFailedMax"
    expression  = "SELECT MAX(VisualizationFailed) FROM SCHEMA(SDRPipeline, ContactId)"
    period      = 300
    return_data = true
  }

  alarm_actions = [var.sns_topic_arn]
  ok_actions    = [var.sns_topic_arn]

  tags = merge(var.tags, {
    Name    = "${var.project_name}-viirs-render-failed"
    Service = "viirs-visualization"
  })
}
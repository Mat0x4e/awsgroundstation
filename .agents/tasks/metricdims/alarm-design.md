# Alarm design (2026-12-21, fix/metric-dimensions)

| Alarm | Decision |
|-------|----------|
| viirs-products-written-zero | Metrics Insights `SELECT MIN(ProductsWritten) FROM SCHEMA(SDRPipeline, ContactId)`, period 3600, 1 eval, LessThanOrEqual 0, notBreaching. MIN: a production zero is never hidden by a trial success (no false negative). False positive: a Polar2Grid trial writing 0 also fires (accepted, worth a look). Never SUM. |
| viirs-render-failed (NEW) | Same pattern on VisualizationFailed (MAX > 0), period 3600. Covers the render-job EXIT-trap metric, which the dimensionless SFN-filter alarms cannot see. |
| sdr-visualization-failed, sync-visualization-failed | Unchanged. They watch the dimensionless SFN log-filter metric (default_value 0), so they do work for the SFN catch path. Only the render-job series (ContactId) was invisible to them; covered by viirs-render-failed. |
| aggregation-opt-drift, sync-receiver-opt-drift | Alarm already had Dimensions InstanceId = instance id. Fix is script side only (InstanceId=$INSTANCE_ID in the SSM documents). notBreaching kept (stopped instance runs no check). |

(a) ProductsWritten is published by the production render and the p2g trial into the same series per ContactId; MIN covers both (see above).
(b) notBreaching: missing datapoint = no render in the period. Consequence: a render that dies before publishing (or SIGKILL with no trap) raises no zero alarm; render-failed covers trapped non-zero exits, SFN catch alarms the dispatch path.
(c) Period 3600: the metric is published once after upload, so a ~15 min render lands in a single bucket; the long period also avoids the sparse-metric adjacent-empty-bucket issue. Latency up to ~60 min.
**SUPERSEDED 2026-12-29 (branch `chore/alarm-ok-actions`):** period changed to 300 s on both hourly alarms (`viirs-products-written-zero`, `viirs-render-failed`). The adjacent-empty-bucket issue does not apply at this period for a once-per-event metric (each contact produces one datapoint well inside a 5-min window). Measured latency at period 300: ALARM in ~40-68 s, recovery in ~25 min. See `docs/CONTACTS.md` "Alarm hardening, 2026-12-29" and `docs/OPERATOR_RUNBOOK.md` "Testing a data path".
Note: old series with dimensions Name/Value stay in CloudWatch (15 months) and do not match SCHEMA(..., ContactId).

"""Tests for lambdas/receiver_arm/handler.py (DDX design 5.5).

Polling time is driven by attempt count x RUNNING_POLL_INTERVAL_SECONDS and
time.sleep is patched, so these run instantly. The lambda_handler tests use a
fake clock (sleep advances monotonic) and boto3 client stubs.
"""

import importlib
import json
import logging
import os
from unittest.mock import MagicMock, call, patch

from botocore.exceptions import ClientError

import pytest

KMS_STOPPED = {
    "State": {"Name": "stopped"},
    "StateReason": {
        "Code": "Client.InvalidKMSKey",
        "Message": "Client.InvalidKMSKey: KMS key invalid",
    },
}
PENDING = {"State": {"Name": "pending"}}
RUNNING = {"State": {"Name": "running"}}


@pytest.fixture
def mod():
    env = {
        "RECEIVER_INSTANCE_ID": "i-0abc",
        "RECEIVER_WAN_PORT": "55888",
        "RECEIVER_LAN_PORT": "50000",
        "RECEIVER_DATAFLOW_IP": "172.31.23.74",
        "VERIFY_TIMEOUT_SECONDS": "120",
    }
    with patch.dict(os.environ, env):
        import lambdas.receiver_arm.handler as m

        yield importlib.reload(m)


def _ec2(*instances):
    ec2 = MagicMock()
    ec2.describe_instances.side_effect = [
        {"Reservations": [{"Instances": [i]}]} for i in instances
    ]
    return ec2


def test_stale_stopped_state_then_pending_then_running_succeeds(mod):
    """Stale stopped+StateReason right after StartInstances must not fail the start."""
    ec2 = _ec2(KMS_STOPPED, KMS_STOPPED, PENDING, RUNNING)
    with patch.object(mod.time, "sleep"):
        mod._wait_for_running(ec2, "i-0abc")
    assert ec2.describe_instances.call_count == 4


def test_pending_then_stopped_fails_fast_with_reason(mod):
    ec2 = _ec2(PENDING, KMS_STOPPED)
    with patch.object(mod.time, "sleep"):
        with pytest.raises(RuntimeError, match="Client.InvalidKMSKey"):
            mod._wait_for_running(ec2, "i-0abc")
    assert ec2.describe_instances.call_count == 2


def test_stopped_beyond_grace_period_fails_with_reason(mod):
    ec2 = MagicMock()
    ec2.describe_instances.return_value = {"Reservations": [{"Instances": [KMS_STOPPED]}]}
    with patch.object(mod.time, "sleep"):
        with pytest.raises(RuntimeError) as exc:
            mod._wait_for_running(ec2, "i-0abc")
    assert "Client.InvalidKMSKey" in str(exc.value)
    assert "did not reach running" not in str(exc.value)
    # polls at 0,5,...,30 s: fails on the first poll at/after the grace period
    expected = mod.STOPPED_GRACE_SECONDS // mod.RUNNING_POLL_INTERVAL_SECONDS + 1
    assert ec2.describe_instances.call_count == expected


def test_slow_pending_still_times_out(mod):
    ec2 = MagicMock()
    ec2.describe_instances.return_value = {"Reservations": [{"Instances": [PENDING]}]}
    with patch.object(mod.time, "sleep"):
        with pytest.raises(RuntimeError, match="did not reach running state within timeout"):
            mod._wait_for_running(ec2, "i-0abc")
    assert ec2.describe_instances.call_count == mod.RUNNING_POLL_MAX_ATTEMPTS


def test_pending_then_running_succeeds(mod):
    ec2 = _ec2(PENDING, RUNNING)
    with patch.object(mod.time, "sleep"):
        mod._wait_for_running(ec2, "i-0abc")
    assert ec2.describe_instances.call_count == 2


# ---------------------------------------------------------------------------
# lambda_handler: tag, start, verify loop, metrics (design 5.5)
# ---------------------------------------------------------------------------

CONTACT = "ccc4fe43-eb79-4ac3-9ebe-80d44330908a"
HEALTH_OK = json.dumps({"ok": True, "failed": [], "checks": {}})


def _health_fail(*ids):
    return json.dumps({"ok": False, "failed": list(ids), "checks": {}})


def _client_error(code, op):
    return ClientError({"Error": {"Code": code, "Message": code}}, op)


class Rig:
    """boto3 stubs + fake clock for lambda_handler tests."""

    def __init__(self, mod, invocations, ssm_online=True):
        self.mod = mod
        self.now = 0.0
        self.parent = MagicMock()  # records cross-client call order
        self.ec2 = self.parent.ec2
        self.ssm = self.parent.ssm
        self.cw = self.parent.cw
        self.ec2.describe_instances.return_value = {
            "Reservations": [{"Instances": [RUNNING]}]
        }
        online = [{"PingStatus": "Online"}] if ssm_online else []
        self.ssm.describe_instance_information.return_value = {
            "InstanceInformationList": online
        }
        self.ssm.send_command.side_effect = [
            {"Command": {"CommandId": f"cmd-{n}"}} for n in range(50)
        ]
        # one entry per health attempt: a GetCommandInvocation response
        self.ssm.get_command_invocation.side_effect = invocations

    def sleep(self, seconds):
        self.now += seconds

    def run(self, event=None):
        clients = {"ec2": self.ec2, "ssm": self.ssm, "cloudwatch": self.cw}
        event = event if event is not None else {"contact_id": CONTACT}
        with patch.object(self.mod.boto3, "client", side_effect=lambda n: clients[n]), \
                patch.object(self.mod.time, "sleep", side_effect=self.sleep), \
                patch.object(self.mod.time, "monotonic", side_effect=lambda: self.now):
            return self.mod.lambda_handler(event, None)

    def metrics(self):
        data = self.cw.put_metric_data.call_args.kwargs["MetricData"]
        assert self.cw.put_metric_data.call_args.kwargs["Namespace"] == "SyncPipeline"
        for d in data:
            assert d["Dimensions"] == [{"Name": "InstanceId", "Value": "i-0abc"}]
        return {d["MetricName"]: d["Value"] for d in data}


def _inv(out, status="Success"):
    return {"Status": status, "StandardOutputContent": out}


def test_tag_is_written_before_start_instances(mod):
    rig = Rig(mod, [_inv(HEALTH_OK)])
    rig.run()
    names = [c[0] for c in rig.parent.mock_calls if c[0] in ("ec2.create_tags", "ec2.start_instances")]
    assert names == ["ec2.create_tags", "ec2.start_instances"]
    rig.ec2.create_tags.assert_called_once_with(
        Resources=["i-0abc"], Tags=[{"Key": "SyncContactId", "Value": CONTACT}]
    )


@pytest.mark.parametrize(
    "bad", ["", "a b", "x" * 65, "id;rm -rf", "../etc", None, 123]
)
def test_invalid_contact_id_rejected_no_tag_no_start(mod, bad):
    rig = Rig(mod, [])
    with pytest.raises(ValueError):
        rig.run({"contact_id": bad})
    rig.ec2.create_tags.assert_not_called()
    rig.ec2.start_instances.assert_not_called()
    rig.ssm.send_command.assert_not_called()


def test_missing_contact_id_rejected(mod):
    rig = Rig(mod, [])
    with pytest.raises(ValueError):
        rig.run({"bucket": "b"})
    rig.ec2.start_instances.assert_not_called()


def test_only_the_health_script_is_sent_never_an_arm_command(mod):
    rig = Rig(mod, [_inv(HEALTH_OK)])
    rig.run()
    assert rig.ssm.send_command.call_count == 1
    kwargs = rig.ssm.send_command.call_args.kwargs
    assert kwargs["DocumentName"] == "AWS-RunShellScript"
    assert kwargs["Parameters"]["commands"] == [
        f"/opt/scripts/sync_receiver_health.sh {CONTACT} 172.31.23.74 55888 50000"
    ]
    assert "arm" not in kwargs["Parameters"]["commands"][0]


def test_health_succeeds_on_third_attempt_and_stops_polling(mod):
    rig = Rig(
        mod,
        [_inv(_health_fail("C4", "C5")), _inv(_health_fail("C5")), _inv(HEALTH_OK)],
    )
    result = rig.run()
    assert rig.ssm.send_command.call_count == 3
    assert result["contact_id"] == CONTACT
    assert rig.metrics() == {
        "ReceiverReadyFailure": 0,
        "DdxReadyFailure": 0,
        "ListenerReadyFailure": 0,
    }
    # attempts are 10 s apart
    assert rig.now >= 2 * mod.VERIFY_RETRY_INTERVAL_SECONDS


def test_health_failure_emits_three_metrics_and_raises(mod):
    # always failing on a DDX check and a listener check
    rig = Rig(mod, [_inv(_health_fail("C2", "C5"))] * 40)
    with pytest.raises(mod.ReceiverNotReady, match="C2"):
        rig.run()
    assert rig.metrics() == {
        "ReceiverReadyFailure": 1,
        "DdxReadyFailure": 1,
        "ListenerReadyFailure": 1,
    }
    # bounded by VERIFY_TIMEOUT_SECONDS (120 s / 10 s retry => at most ~13 attempts)
    assert 2 <= rig.ssm.send_command.call_count <= 13


def test_listener_only_failure_sets_only_listener_and_receiver_metrics(mod):
    rig = Rig(mod, [_inv(_health_fail("C4"))] * 40)
    with pytest.raises(mod.ReceiverNotReady):
        rig.run()
    assert rig.metrics() == {
        "ReceiverReadyFailure": 1,
        "DdxReadyFailure": 0,
        "ListenerReadyFailure": 1,
    }


def test_ddx_only_failure_sets_only_ddx_and_receiver_metrics(mod):
    rig = Rig(mod, [_inv(_health_fail("C6"))] * 40)
    with pytest.raises(mod.ReceiverNotReady):
        rig.run()
    assert rig.metrics() == {
        "ReceiverReadyFailure": 1,
        "DdxReadyFailure": 1,
        "ListenerReadyFailure": 0,
    }


def test_ssm_never_online_emits_metric_and_raises_without_health_command(mod):
    rig = Rig(mod, [], ssm_online=False)
    with pytest.raises(RuntimeError, match="did not report Online"):
        rig.run()
    assert rig.ssm.describe_instance_information.call_count == mod.SSM_ONLINE_POLL_MAX_ATTEMPTS
    rig.ssm.send_command.assert_not_called()
    assert rig.metrics()["ReceiverReadyFailure"] == 1


def test_tag_failure_still_starts_then_raises_with_metric(mod):
    rig = Rig(mod, [])
    rig.ec2.create_tags.side_effect = _client_error("UnauthorizedOperation", "CreateTags")
    with pytest.raises(RuntimeError, match="started anyway"):
        rig.run()
    rig.ec2.start_instances.assert_called_once_with(InstanceIds=["i-0abc"])
    assert rig.metrics()["ReceiverReadyFailure"] == 1


def test_start_error_other_than_incorrect_state_propagates(mod):
    rig = Rig(mod, [])
    rig.ec2.start_instances.side_effect = _client_error("UnauthorizedOperation", "StartInstances")
    with pytest.raises(ClientError):
        rig.run()


def test_incorrect_instance_state_on_start_is_tolerated(mod):
    rig = Rig(mod, [_inv(HEALTH_OK)])
    rig.ec2.start_instances.side_effect = _client_error("IncorrectInstanceState", "StartInstances")
    assert rig.run()["instance_id"] == "i-0abc"


def test_time_to_ready_in_result_and_log(mod, caplog):
    rig = Rig(mod, [_inv(_health_fail("C5")), _inv(HEALTH_OK)])
    with caplog.at_level(logging.INFO):
        result = rig.run()
    assert result["time_to_ready_seconds"] == rig.now  # only sleeps advance the clock
    assert result["time_to_ready_seconds"] >= mod.VERIFY_RETRY_INTERVAL_SECONDS
    logged = [
        json.loads(r.getMessage())
        for r in caplog.records
        if r.getMessage().startswith("{")
    ]
    done = [d for d in logged if d.get("action") == "receiver_arm_complete"]
    assert done and done[0]["time_to_ready_seconds"] == result["time_to_ready_seconds"]


def test_invocation_pending_is_polled_every_3_seconds(mod):
    rig = Rig(mod, [_inv("", "InProgress"), _inv("", "InProgress"), _inv(HEALTH_OK)])
    rig.run()
    assert rig.ssm.send_command.call_count == 1
    assert rig.ssm.get_command_invocation.call_count == 3
    assert rig.now == 2 * mod.INVOCATION_POLL_INTERVAL_SECONDS


def test_invocation_does_not_exist_yet_is_retried(mod):
    rig = Rig(
        mod,
        [_client_error("InvocationDoesNotExist", "GetCommandInvocation"), _inv(HEALTH_OK)],
    )
    rig.run()
    assert rig.ssm.get_command_invocation.call_count == 2


def test_non_json_health_output_counts_as_failure(mod):
    rig = Rig(mod, [_inv("boom: not json", "Failed")] * 40)
    with pytest.raises(mod.ReceiverNotReady, match="command-Failed"):
        rig.run()
    assert rig.metrics()["ReceiverReadyFailure"] == 1

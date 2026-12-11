"""Receiver Arm Lambda for the synchronous NOAA-20 pipeline (DDX design 5.5).

Invoked directly by the EventBridge PREPASS rule. There is no arming command
any more: the Dataflow Endpoint application (DDX) and the listener service
start by themselves at boot. This Lambda only

  1. validates the contact id and writes it as the instance tag
     ``SyncContactId`` (the listener reads it over IMDS), BEFORE the start,
  2. starts the instance and waits for ``running`` and for SSM Online,
  3. runs the read-only health script (``sync_receiver_health.sh``) until all
     checks pass or ``VERIFY_TIMEOUT_SECONDS`` elapses,
  4. emits the CloudWatch metrics ``ReceiverReadyFailure``,
     ``DdxReadyFailure`` and ``ListenerReadyFailure`` (namespace
     ``SyncPipeline``, dimension ``InstanceId``) and logs the time-to-ready.

Capture does not depend on this Lambda after the tag and the start: if it dies
or fails, DDX and the listener still come up and the pass is recorded
(an untagged start records into ``unassigned-*`` and finish adopts it).

Terraform-side config: Python 3.12 runtime, 540 s timeout (design 5.5 budget).
"""

import json
import logging
import os
import re
import time

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(logging.INFO)

INSTANCE_ID = os.environ["RECEIVER_INSTANCE_ID"]
WAN_PORT = os.environ.get("RECEIVER_WAN_PORT", "55888")
LAN_PORT = os.environ.get("RECEIVER_LAN_PORT", "50000")
DATAFLOW_IP = os.environ.get("RECEIVER_DATAFLOW_IP", "")
VERIFY_TIMEOUT_SECONDS = int(os.environ.get("VERIFY_TIMEOUT_SECONDS", "120"))

HEALTH_SCRIPT_PATH = "/opt/scripts/sync_receiver_health.sh"
HEALTH_EXECUTION_TIMEOUT = 60
TAG_KEY = "SyncContactId"
CONTACT_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")  # same syntax as the listener

METRIC_NAMESPACE = "SyncPipeline"
# Which failed health check ids feed which metric (design 5.6).
DDX_CHECKS = ("C1", "C2", "C3", "C6", "C7")
LISTENER_CHECKS = ("C4", "C5")

RUNNING_POLL_INTERVAL_SECONDS = 5
RUNNING_POLL_MAX_ATTEMPTS = 48  # 48 x 5s = 240s max
STOPPED_GRACE_SECONDS = 30  # see _wait_for_running: tolerate stale "stopped" after start
_FAILED_START_STATES = ("stopped", "stopping", "shutting-down", "terminated")
SSM_ONLINE_POLL_INTERVAL_SECONDS = 5
SSM_ONLINE_POLL_MAX_ATTEMPTS = 24  # 24 x 5s = 120s max
VERIFY_RETRY_INTERVAL_SECONDS = 10
INVOCATION_POLL_INTERVAL_SECONDS = 3
_INVOCATION_PENDING = ("Pending", "InProgress", "Delayed", "Cancelling")


class ReceiverNotReady(RuntimeError):
    """Raised when the receiver did not pass its readiness checks."""


def lambda_handler(event, context):
    """Tag, start and verify the receiver ahead of AOS.

    Expected event key: ``contact_id`` (the Ground Station contact id). Other
    keys sent by the EventBridge input transformer are ignored.

    Returns a dict with ``instance_id``, ``contact_id`` and
    ``time_to_ready_seconds``.
    """
    contact_id = event.get("contact_id")
    if not isinstance(contact_id, str) or not CONTACT_ID_RE.match(contact_id):
        logger.error(
            json.dumps({"action": "receiver_arm_invalid_contact_id", "contact_id": repr(contact_id)[:80]})
        )
        raise ValueError(f"Invalid contact_id (expected {CONTACT_ID_RE.pattern}): {contact_id!r}")

    logger.info(
        json.dumps(
            {"action": "receiver_arm_start", "instance_id": INSTANCE_ID, "contact_id": contact_id}
        )
    )

    ec2 = boto3.client("ec2")
    ssm = boto3.client("ssm")
    cloudwatch = boto3.client("cloudwatch")

    tag_error = None
    try:
        _tag_contact(ec2, INSTANCE_ID, contact_id)
    except ClientError as e:
        # Not fatal for capture: an untagged start records into unassigned-*
        # and finish adopts it. Start anyway, raise at the end.
        tag_error = e
        logger.error(
            json.dumps(
                {"action": "contact_tag_error", "instance_id": INSTANCE_ID, "error": str(e)}
            )
        )

    started_at = time.monotonic()
    _start_instance(ec2, INSTANCE_ID)

    if tag_error is not None:
        _emit_metrics(cloudwatch, INSTANCE_ID, receiver=1, ddx=0, listener=0)
        raise RuntimeError(
            f"Tagging {INSTANCE_ID} with {TAG_KEY} failed (instance was started anyway): {tag_error}"
        ) from tag_error

    try:
        _wait_for_running(ec2, INSTANCE_ID)
        _wait_for_ssm_online(ssm, INSTANCE_ID)
    except RuntimeError:
        _emit_metrics(cloudwatch, INSTANCE_ID, receiver=1, ddx=0, listener=0)
        raise

    failed = _verify_until_ready(ssm, INSTANCE_ID, contact_id)
    time_to_ready = round(time.monotonic() - started_at, 1)

    if failed:
        _emit_metrics(
            cloudwatch,
            INSTANCE_ID,
            receiver=1,
            ddx=int(any(c in DDX_CHECKS for c in failed)),
            listener=int(any(c in LISTENER_CHECKS for c in failed)),
        )
        logger.error(
            json.dumps(
                {
                    "action": "receiver_not_ready",
                    "instance_id": INSTANCE_ID,
                    "failed_checks": failed,
                    "elapsed_seconds": time_to_ready,
                }
            )
        )
        raise ReceiverNotReady(
            f"Receiver {INSTANCE_ID} not ready after {VERIFY_TIMEOUT_SECONDS}s: failed checks {failed}"
        )

    _emit_metrics(cloudwatch, INSTANCE_ID, receiver=0, ddx=0, listener=0)
    logger.info(
        json.dumps(
            {
                "action": "receiver_arm_complete",
                "instance_id": INSTANCE_ID,
                "contact_id": contact_id,
                "time_to_ready_seconds": time_to_ready,
            }
        )
    )
    return {
        "instance_id": INSTANCE_ID,
        "contact_id": contact_id,
        "time_to_ready_seconds": time_to_ready,
    }


def _tag_contact(ec2, instance_id, contact_id):
    """Write the SyncContactId tag (works on a stopped instance)."""
    ec2.create_tags(Resources=[instance_id], Tags=[{"Key": TAG_KEY, "Value": contact_id}])
    logger.info(
        json.dumps({"action": "contact_tagged", "instance_id": instance_id, "contact_id": contact_id})
    )


def _start_instance(ec2, instance_id):
    """Send StartInstances request. Tolerates already-running state."""
    try:
        ec2.start_instances(InstanceIds=[instance_id])
        logger.info(
            json.dumps({"action": "instance_start_requested", "instance_id": instance_id})
        )
    except ClientError as e:
        error_code = e.response["Error"]["Code"]
        if error_code == "IncorrectInstanceState":
            logger.info(
                json.dumps(
                    {
                        "action": "instance_already_running",
                        "instance_id": instance_id,
                    }
                )
            )
        else:
            logger.error(
                json.dumps(
                    {
                        "action": "instance_start_error",
                        "instance_id": instance_id,
                        "error": str(e),
                    }
                )
            )
            raise


def _wait_for_running(ec2, instance_id):
    """Poll DescribeInstances until instance is running. Raises RuntimeError on timeout."""
    left_stopped = False
    for attempt in range(RUNNING_POLL_MAX_ATTEMPTS):
        resp = ec2.describe_instances(InstanceIds=[instance_id])
        instance = resp["Reservations"][0]["Instances"][0]
        state = instance["State"]["Name"]
        reason = instance.get("StateReason") or {}
        reason_code = reason.get("Code")
        reason_message = reason.get("Message")

        logger.info(
            json.dumps(
                {
                    "action": "instance_state_poll",
                    "instance_id": instance_id,
                    "state": state,
                    "state_reason_code": reason_code,
                    "attempt": attempt + 1,
                }
            )
        )

        if state == "running":
            return

        if state in ("pending", "running"):
            left_stopped = True

        # Fail fast, but only on evidence the start really failed.
        # Right after StartInstances, DescribeInstances is eventually
        # consistent and can still return the PREVIOUS "stopped" state with
        # the PREVIOUS StateReason (seen live 2026-11-23: a stale
        # Client.InvalidKMSKey from contact #8, 91 ms after a start that then
        # succeeded). So stopped/stopping only counts as a failure when:
        #   - the instance was already seen leaving stopped (pending ->
        #     stopped is a genuine failed start), or
        #   - it is still stopped after STOPPED_GRACE_SECONDS (a healthy
        #     start leaves stopped within a few seconds; 30 s is generous
        #     for EC2 eventual consistency yet small vs the 240 s budget).
        # shutting-down / terminated are never stale-start artefacts.
        elapsed = attempt * RUNNING_POLL_INTERVAL_SECONDS
        stale_possible = (
            state in ("stopped", "stopping")
            and not left_stopped
            and elapsed < STOPPED_GRACE_SECONDS
        )
        if state in _FAILED_START_STATES and not stale_possible:
            logger.error(
                json.dumps(
                    {
                        "action": "instance_start_failed",
                        "instance_id": instance_id,
                        "state": state,
                        "state_reason_code": reason_code,
                        "state_reason_message": reason_message,
                    }
                )
            )
            raise RuntimeError(
                f"Instance {instance_id} failed to start: state={state}, "
                f"StateReason code={reason_code}, message={reason_message}"
            )

        time.sleep(RUNNING_POLL_INTERVAL_SECONDS)

    raise RuntimeError(
        f"Instance {instance_id} did not reach running state within timeout"
    )


def _wait_for_ssm_online(ssm, instance_id):
    """Poll DescribeInstanceInformation until the SSM agent reports Online.

    EC2 'running' only means the OS has booted -- the SSM agent registers a
    little after that. The health script is sent over SSM, so it needs the
    agent Online. Raises RuntimeError on timeout.
    """
    for attempt in range(SSM_ONLINE_POLL_MAX_ATTEMPTS):
        resp = ssm.describe_instance_information(
            Filters=[{"Key": "InstanceIds", "Values": [instance_id]}]
        )
        info_list = resp.get("InstanceInformationList", [])
        ping_status = info_list[0]["PingStatus"] if info_list else "Unregistered"

        logger.info(
            json.dumps(
                {
                    "action": "ssm_online_poll",
                    "instance_id": instance_id,
                    "ping_status": ping_status,
                    "attempt": attempt + 1,
                }
            )
        )

        if ping_status == "Online":
            return

        time.sleep(SSM_ONLINE_POLL_INTERVAL_SECONDS)

    raise RuntimeError(
        f"SSM agent on instance {instance_id} did not report Online within timeout"
    )


def _verify_until_ready(ssm, instance_id, contact_id):
    """Run the health script every 10 s until it passes or the timeout elapses.

    Returns an empty list on success, else the failed check ids of the last
    attempt (``["unparseable"]`` / ``["command-<status>"]`` when the script
    produced no usable JSON).
    """
    deadline = time.monotonic() + VERIFY_TIMEOUT_SECONDS
    attempt = 0
    while True:
        attempt += 1
        failed = _run_health_check(ssm, instance_id, contact_id, deadline)
        logger.info(
            json.dumps(
                {
                    "action": "verify_attempt",
                    "instance_id": instance_id,
                    "attempt": attempt,
                    "failed_checks": failed,
                }
            )
        )
        if not failed:
            return []
        if time.monotonic() + VERIFY_RETRY_INTERVAL_SECONDS >= deadline:
            return failed
        time.sleep(VERIFY_RETRY_INTERVAL_SECONDS)


def _run_health_check(ssm, instance_id, contact_id, deadline):
    """One SendCommand + GetCommandInvocation poll. Returns failed check ids."""
    command_line = (
        f"{HEALTH_SCRIPT_PATH} {contact_id} {DATAFLOW_IP} {WAN_PORT} {LAN_PORT}"
    )
    try:
        response = ssm.send_command(
            InstanceIds=[instance_id],
            DocumentName="AWS-RunShellScript",
            Parameters={
                "commands": [command_line],
                "executionTimeout": [str(HEALTH_EXECUTION_TIMEOUT)],
            },
            TimeoutSeconds=HEALTH_EXECUTION_TIMEOUT,
            Comment=f"Verify sync receiver for contact {contact_id}",
        )
    except ClientError as e:
        logger.error(
            json.dumps(
                {"action": "ssm_send_command_error", "instance_id": instance_id, "error": str(e)}
            )
        )
        return ["send_command"]
    command_id = response["Command"]["CommandId"]

    status = "Pending"
    inv = {}
    while True:
        try:
            inv = ssm.get_command_invocation(CommandId=command_id, InstanceId=instance_id)
            status = inv.get("Status", "Pending")
        except ClientError as e:
            # The invocation can be unknown for a moment right after SendCommand.
            if e.response["Error"]["Code"] != "InvocationDoesNotExist":
                raise
            status = "Pending"
        if status not in _INVOCATION_PENDING:
            break
        if time.monotonic() >= deadline:
            return ["timeout"]
        time.sleep(INVOCATION_POLL_INTERVAL_SECONDS)

    # The script exits 1 on a failed check but still prints its JSON.
    try:
        report = json.loads(inv.get("StandardOutputContent") or "")
        if bool(report["ok"]):
            return []
        failed = [str(c) for c in report.get("failed", [])]
        return failed or ["unknown"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return ["unparseable" if status == "Success" else f"command-{status}"]


def _emit_metrics(cloudwatch, instance_id, receiver, ddx, listener):
    """Publish the three 0/1 readiness metrics; never raises."""
    dims = [{"Name": "InstanceId", "Value": instance_id}]
    try:
        cloudwatch.put_metric_data(
            Namespace=METRIC_NAMESPACE,
            MetricData=[
                {"MetricName": "ReceiverReadyFailure", "Dimensions": dims, "Value": receiver, "Unit": "Count"},
                {"MetricName": "DdxReadyFailure", "Dimensions": dims, "Value": ddx, "Unit": "Count"},
                {"MetricName": "ListenerReadyFailure", "Dimensions": dims, "Value": listener, "Unit": "Count"},
            ],
        )
    except ClientError as e:
        logger.error(json.dumps({"action": "put_metric_error", "error": str(e)}))

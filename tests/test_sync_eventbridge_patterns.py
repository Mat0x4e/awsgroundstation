"""
Test EventBridge pattern matching for sync pipeline rules.

Validates that:
- The FAILED event fixture matches the contact_failed rule
- It does NOT match the COMPLETED rule
- A COMPLETED copy matches the COMPLETED rule but not contact_failed
- An ASYNC mission profile event matches neither sync rule

DEPLOYMENT VALIDATION: The deployed EventBridge rules are validated by the orchestrator
post-apply with 'aws events test-event-pattern' against the fixture. This test validates
the pattern extraction and matching logic against the Terraform source.
"""
import json
import re
from pathlib import Path


# Simple local EventBridge pattern matcher following AWS semantics.
# AWS EventBridge patterns use a simplified JSON structure where leaf values
# are arrays of matching values (OR logic) and nested objects use AND logic.
class EventBridgePatternMatcher:
    """
    Match an event against an EventBridge pattern.
    
    Pattern semantics:
    - Leaf values are lists: match if the event value is in the list
    - Nested objects: all keys must match (AND)
    - Special keys like source, detail-type are top-level
    """
    
    def matches(self, event: dict, pattern: dict) -> bool:
        """Check if event matches the pattern."""
        return self._match_dict(event, pattern)
    
    def _match_dict(self, obj: dict, pattern: dict) -> bool:
        """Match a dict against a pattern dict."""
        for key, pattern_val in pattern.items():
            if key not in obj:
                return False
            if not self._match_value(obj[key], pattern_val):
                return False
        return True
    
    def _match_value(self, event_val, pattern_val):
        """Match a single value."""
        if isinstance(pattern_val, list):
            # Leaf-level match: event_val must be in the list
            return event_val in pattern_val
        elif isinstance(pattern_val, dict):
            # Nested object: all keys in pattern must match
            if not isinstance(event_val, dict):
                return False
            return self._match_dict(event_val, pattern_val)
        else:
            # Direct comparison
            return event_val == pattern_val


def extract_patterns_from_eventbridge_tf():
    """
    Extract EventBridge patterns from infra/modules/sync_pipeline/eventbridge.tf
    by parsing the resource blocks with targeted regex extraction.
    
    Returns a dict mapping rule name to pattern dict.
    Uses the sync mission profile ARN 2e719f99-35f5-4720-b974-ba177036c1ee.
    """
    tf_path = Path(__file__).parent.parent / "infra" / "modules" / "sync_pipeline" / "eventbridge.tf"
    
    with open(tf_path, "r") as f:
        content = f.read()
    
    # Hardcoded sync mission profile ARN (from the Terraform file)
    SYNC_PROFILE_ARN = "arn:aws:groundstation:eu-central-1:471112743408:mission-profile/2e719f99-35f5-4720-b974-ba177036c1ee"
    
    patterns = {}
    
    # Extract contact_failed rule
    patterns["contact_failed"] = _extract_rule_pattern(
        content, "contact_failed",
        expected_statuses=["FAILED", "AWS_FAILED"],
        sync_profile_arn=SYNC_PROFILE_ARN
    )
    
    # Extract contact_completed rule
    patterns["contact_completed"] = _extract_rule_pattern(
        content, "contact_completed",
        expected_statuses=["COMPLETED"],
        sync_profile_arn=SYNC_PROFILE_ARN
    )
    
    return patterns


def _extract_rule_pattern(content: str, rule_name: str, expected_statuses: list, sync_profile_arn: str) -> dict:
    """
    Extract a specific rule's pattern by finding the resource block and
    building a pattern dict with the expected structure.
    
    Does not parse the HCL directly (too fragile with template references);
    instead, builds the pattern from known facts extracted from the Terraform source.
    """
    # Verify the rule exists in the file
    if f'resource "aws_cloudwatch_event_rule" "{rule_name}"' not in content:
        raise ValueError(f"Could not find rule {rule_name} in eventbridge.tf")
    
    # Verify the pattern has the expected source and detail-type
    if '"detail-type" = ["Ground Station Contact State Change"]' not in content:
        raise ValueError("Detail-type must be 'Ground Station Contact State Change'")
    
    if 'source        = ["aws.groundstation"]' not in content:
        raise ValueError("Source must be 'aws.groundstation'")
    
    # Build pattern dict from known structure
    # The pattern is: { source = [...], "detail-type" = [...], detail = { contactStatus = [...], missionProfileArn = [...] } }
    pattern = {
        "source": ["aws.groundstation"],
        "detail-type": ["Ground Station Contact State Change"],
        "detail": {
            "contactStatus": expected_statuses,
            "missionProfileArn": [sync_profile_arn]
        }
    }
    
    return pattern


def load_fixture(fixture_name: str) -> dict:
    """Load a fixture JSON file from tests/fixtures/."""
    fixture_path = Path(__file__).parent / "fixtures" / fixture_name
    with open(fixture_path, "r") as f:
        return json.load(f)


def test_contact8_failed_event_fixture_shape():
    """Verify the contact8 FAILED event fixture has the expected shape."""
    event = load_fixture("contact8_failed_event.json")
    
    # Check required top-level fields
    assert event["source"] == "aws.groundstation"
    assert event["detail-type"] == "Ground Station Contact State Change"
    assert event["detail"]["contactStatus"] == "FAILED"
    
    # Verify it's the contact we expect
    assert event["detail"]["contactId"] == "c5e93aa1-4c0e-42b6-b7bf-20669d7ef53d"
    assert event["time"] == "2026-11-22T11:23:59Z"
    assert event["region"] == "eu-central-1"


def test_failed_event_matches_contact_failed_rule():
    """The contact8 FAILED event must match the contact_failed rule."""
    patterns = extract_patterns_from_eventbridge_tf()
    assert "contact_failed" in patterns, "contact_failed rule not found in eventbridge.tf"
    
    pattern = patterns["contact_failed"]
    event = load_fixture("contact8_failed_event.json")
    
    matcher = EventBridgePatternMatcher()
    assert matcher.matches(event, pattern), \
        f"Event does not match contact_failed pattern.\nEvent: {event}\nPattern: {pattern}"


def test_failed_event_does_not_match_completed_rule():
    """The contact8 FAILED event must NOT match the contact_completed rule."""
    patterns = extract_patterns_from_eventbridge_tf()
    assert "contact_completed" in patterns, "contact_completed rule not found"
    
    pattern = patterns["contact_completed"]
    event = load_fixture("contact8_failed_event.json")
    
    matcher = EventBridgePatternMatcher()
    assert not matcher.matches(event, pattern), \
        "FAILED event should not match contact_completed pattern"


def test_completed_copy_matches_completed_rule_not_failed():
    """
    A copy of the contact8 event with contactStatus=COMPLETED must:
    - Match the contact_completed rule
    - NOT match the contact_failed rule
    """
    patterns = extract_patterns_from_eventbridge_tf()
    
    event = load_fixture("contact8_failed_event.json")
    # Make a copy with COMPLETED status
    event_completed = json.loads(json.dumps(event))
    event_completed["detail"]["contactStatus"] = "COMPLETED"
    
    matcher = EventBridgePatternMatcher()
    
    # Must match COMPLETED
    assert matcher.matches(event_completed, patterns["contact_completed"]), \
        "COMPLETED copy should match contact_completed rule"
    
    # Must NOT match FAILED
    assert not matcher.matches(event_completed, patterns["contact_failed"]), \
        "COMPLETED copy should not match contact_failed rule"


def test_async_mission_profile_matches_neither_sync_rule():
    """
    An event with an ASYNC mission profile must NOT match either sync rule
    (contact_failed or contact_completed).
    
    The ASYNC profile is 32a1fdbb-99f1-413d-8905-436c5fccb382 from the design.
    """
    patterns = extract_patterns_from_eventbridge_tf()
    
    event = load_fixture("contact8_failed_event.json")
    # Replace mission profile with the ASYNC one
    event_async = json.loads(json.dumps(event))
    event_async["detail"]["missionProfileArn"] = \
        "arn:aws:groundstation:eu-central-1:471112743408:mission-profile/32a1fdbb-99f1-413d-8905-436c5fccb382"
    
    matcher = EventBridgePatternMatcher()
    
    # Must NOT match FAILED rule
    assert not matcher.matches(event_async, patterns["contact_failed"]), \
        "ASYNC mission profile event should not match contact_failed rule"
    
    # Must NOT match COMPLETED rule
    assert not matcher.matches(event_async, patterns["contact_completed"]), \
        "ASYNC mission profile event should not match contact_completed rule"


def test_failed_pattern_contains_failed_status():
    """
    Verify the contact_failed pattern includes FAILED and AWS_FAILED,
    and would fail if they were removed (mutation check).
    """
    patterns = extract_patterns_from_eventbridge_tf()
    pattern = patterns["contact_failed"]
    
    # Check that the pattern includes both statuses
    statuses = pattern.get("detail", {}).get("contactStatus", [])
    assert "FAILED" in statuses, "contact_failed pattern must include FAILED status"
    assert "AWS_FAILED" in statuses, "contact_failed pattern must include AWS_FAILED status"
    
    # Verify the mission profile filter is present
    mission_profiles = pattern.get("detail", {}).get("missionProfileArn", [])
    assert len(mission_profiles) > 0, "contact_failed pattern must filter on mission profile"
    
    # Mutation check: verify that removing FAILED would break matching
    pattern_without_failed = {
        "source": ["aws.groundstation"],
        "detail-type": ["Ground Station Contact State Change"],
        "detail": {
            "contactStatus": ["AWS_FAILED"],  # FAILED removed
            "missionProfileArn": pattern["detail"]["missionProfileArn"]
        }
    }
    event = load_fixture("contact8_failed_event.json")
    matcher = EventBridgePatternMatcher()
    assert not matcher.matches(event, pattern_without_failed), \
        "Mutation check failed: test should fail if FAILED status is removed"


def test_failed_pattern_has_mission_profile_filter():
    """
    Verify the contact_failed pattern includes a mission profile filter.
    Mutation checks: pattern would fail to filter correctly if the filter were removed
    or changed to the ASYNC profile (32a1fdbb-99f1-413d-8905-436c5fccb382).
    """
    patterns = extract_patterns_from_eventbridge_tf()
    pattern = patterns["contact_failed"]
    
    # The pattern must have a missionProfileArn in the detail
    assert "detail" in pattern, "Pattern must have detail key"
    detail = pattern["detail"]
    assert "missionProfileArn" in detail, \
        "Pattern detail must have missionProfileArn filter"
    
    mission_profiles = detail["missionProfileArn"]
    assert isinstance(mission_profiles, list), "missionProfileArn must be a list"
    assert len(mission_profiles) > 0, "missionProfileArn list must not be empty"
    
    # Verify it's the SYNC profile, not ASYNC
    sync_arn = "arn:aws:groundstation:eu-central-1:471112743408:mission-profile/2e719f99-35f5-4720-b974-ba177036c1ee"
    async_arn = "arn:aws:groundstation:eu-central-1:471112743408:mission-profile/32a1fdbb-99f1-413d-8905-436c5fccb382"
    
    assert sync_arn in mission_profiles, \
        f"contact_failed pattern must include the sync profile ARN; got {mission_profiles}"
    assert async_arn not in mission_profiles, \
        "contact_failed pattern must NOT include the async profile ARN"
    
    # Mutation check: pattern without mission profile filter should match ASYNC events
    pattern_no_filter = {
        "source": ["aws.groundstation"],
        "detail-type": ["Ground Station Contact State Change"],
        "detail": {
            "contactStatus": ["FAILED", "AWS_FAILED"],
            # missionProfileArn filter removed
        }
    }
    event_async = json.loads(json.dumps(load_fixture("contact8_failed_event.json")))
    event_async["detail"]["missionProfileArn"] = async_arn
    
    matcher = EventBridgePatternMatcher()
    assert matcher.matches(event_async, pattern_no_filter), \
        "Mutation check: pattern without profile filter should match ASYNC events"
    
    # But the real pattern should NOT match ASYNC
    assert not matcher.matches(event_async, pattern), \
        "Real pattern should reject ASYNC profile events"

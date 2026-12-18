"""Guard tests for D8 (sync path SG split + dedicated DFEG role), Step A level.

Reads the Terraform sources of infra/modules/sync_pipeline (no AWS call, no
terraform binary). Spec: .kiro/specs/d8-sg-role-split (R1-R3, R9; design 12).
No HCL parser is installed in the test env (spec gap G4), so a small
brace-matching extractor is used over the .tf text.

Step B (DFEG swap) and Step C (self rules removed) assertions are added in
their own steps; they are intentionally absent here.
"""
import re
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "infra" / "modules" / "sync_pipeline"
ENDPOINT_SG = "aws_security_group.dataflow_endpoint"
RECEIVER_SG = "aws_security_group.receiver"


def _read(name: str) -> str:
    text = (MODULE / name).read_text(encoding="utf-8")
    # Drop whole-line comments so commented-out code cannot satisfy or break a check.
    return "\n".join(
        ln for ln in text.splitlines() if not re.match(r"\s*(#|//)", ln)
    )


def _match_braces(text: str, open_idx: int) -> str:
    """Return the text between the brace at open_idx and its matching close."""
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1 : i]
    raise AssertionError("unbalanced braces")


def _resource(filename: str, rtype: str, rname: str) -> str:
    text = _read(filename)
    m = re.search(rf'resource\s+"{rtype}"\s+"{rname}"\s*\{{', text)
    assert m, f'resource "{rtype}" "{rname}" not found in {filename}'
    return _match_braces(text, m.end() - 1)


def _sub_blocks(body: str, kind: str) -> list[str]:
    out = []
    for m in re.finditer(rf"^\s*{kind}\s*\{{", body, re.M):
        out.append(_match_braces(body, m.end() - 1))
    return out


def _policy_actions(body: str) -> list[str]:
    actions = []
    for m in re.finditer(r"Action\s*=\s*(\[[^\]]*\]|\"[^\"]*\")", body):
        actions += re.findall(r'"([^"]*)"', m.group(1))
    return actions


def _is_udp_to_endpoint(block: str) -> bool:
    return (
        re.search(r'protocol\s*=\s*"udp"', block) is not None
        and re.search(
            rf"security_groups\s*=\s*\[[^\]]*{re.escape(ENDPOINT_SG)}\.id", block
        )
        is not None
    )


# --- R1: endpoint SG and rules ------------------------------------------------

def test_endpoint_sg_resource_exists_and_has_no_open_inline_rules():
    body = _resource("ec2.tf", "aws_security_group", "dataflow_endpoint")
    assert "vpc_id" in body
    # Rules are standalone; no inline rule may open the endpoint SG to the world.
    assert "0.0.0.0/0" not in body
    assert not _sub_blocks(body, "egress") and not _sub_blocks(body, "ingress")


def test_endpoint_sg_standalone_udp_rules_peer_is_receiver_sg():
    for rtype in (
        "aws_vpc_security_group_egress_rule",
        "aws_vpc_security_group_ingress_rule",
    ):
        names = {
            "aws_vpc_security_group_egress_rule": "endpoint_to_receiver",
            "aws_vpc_security_group_ingress_rule": "endpoint_from_receiver",
        }
        body = _resource("ec2.tf", rtype, names[rtype])
        assert f"security_group_id            = {ENDPOINT_SG}.id" in body
        assert f"referenced_security_group_id = {RECEIVER_SG}.id" in body
        assert '"udp"' in body


def test_instance_sg_has_udp_ingress_and_egress_peered_to_endpoint_sg():
    body = _resource("ec2.tf", "aws_security_group", "receiver")
    ingress = [b for b in _sub_blocks(body, "ingress") if _is_udp_to_endpoint(b)]
    egress = [b for b in _sub_blocks(body, "egress") if _is_udp_to_endpoint(b)]
    assert len(ingress) == 1, "instance SG needs UDP ingress from the endpoint SG"
    assert len(egress) == 1, "instance SG needs UDP egress to the endpoint SG"


# --- R3: dedicated DFEG role --------------------------------------------------

def test_dfeg_role_trust_has_both_confused_deputy_conditions():
    body = _resource("iam.tf", "aws_iam_role", "dfeg")
    assert "groundstation.amazonaws.com" in body
    assert "aws:SourceAccount" in body
    assert "aws:SourceArn" in body


def test_dfeg_policy_has_no_s3_kms_or_wildcard_action():
    body = _resource("iam.tf", "aws_iam_role_policy", "dfeg")
    actions = _policy_actions(body)
    assert actions, "scan found no Action in the dfeg policy"
    assert "ec2:CreateNetworkInterface" in actions
    bad = [a for a in actions if a == "*" or a.startswith(("s3:", "kms:")) or a.endswith(":*")]
    assert not bad, f"forbidden actions in the DFEG role policy: {bad}"


# --- Step B: DFEG uses the endpoint SG and the dedicated role -------------------

def _dfeg_block() -> str:
    return _resource("ec2.tf", "awscc_groundstation_dataflow_endpoint_group", "receiver")


def test_dfeg_uses_dedicated_role_not_shared_role_var():
    body = _dfeg_block()
    assert re.search(r"role_arn\s*=\s*aws_iam_role\.dfeg\.arn", body)
    assert "var.groundstation_role_arn" not in body


def test_dfeg_security_group_ids_is_endpoint_sg_only():
    body = _dfeg_block()
    m = re.search(r"security_group_ids\s*=\s*\[([^\]]*)\]", body)
    assert m, "security_group_ids not found in the DFEG block"
    assert m.group(1).strip() == f"{ENDPOINT_SG}.id"
    assert RECEIVER_SG not in m.group(1)


# --- R2: canary on the endpoint SG --------------------------------------------

def test_canary_uses_endpoint_sg_not_instance_sg():
    body = _resource("network_canary.tf", "aws_lambda_function", "network_canary")
    vpc = _sub_blocks(body, "vpc_config")
    assert len(vpc) == 1
    assert f"{ENDPOINT_SG}.id" in vpc[0]
    assert f"{RECEIVER_SG}.id" not in vpc[0]


# --- Step C: self rules removed, shared role has no ec2: ----------------------

SECURITY_MAIN = (
    Path(__file__).resolve().parents[1] / "infra" / "modules" / "security" / "main.tf"
)


def _shared_role_policy() -> str:
    text = "\n".join(
        ln
        for ln in SECURITY_MAIN.read_text(encoding="utf-8").splitlines()
        if not re.match(r"\s*(#|//)", ln)
    )
    m = re.search(r'resource\s+"aws_iam_role_policy"\s+"groundstation"\s*\{', text)
    assert m, "aws_iam_role_policy.groundstation not found"
    return _match_braces(text, m.end() - 1)


def test_instance_sg_has_no_self_rule():
    body = _resource("ec2.tf", "aws_security_group", "receiver")
    blocks = _sub_blocks(body, "ingress") + _sub_blocks(body, "egress")
    assert blocks, "instance SG lost all its inline rules"
    selfish = [b for b in blocks if re.search(r"\bself\s*=\s*true\b", b)]
    assert not selfish, "instance SG must not carry a self = true rule (D8 Step C)"


def test_shared_role_policy_has_no_ec2_action():
    actions = _policy_actions(_shared_role_policy())
    assert actions, "scan found no Action in the shared role policy"
    ec2 = [a for a in actions if a.startswith("ec2:") or a == "ec2:*"]
    assert not ec2, f"ec2 actions must live on the DFEG role only: {ec2}"


def test_shared_role_policy_keeps_s3_and_kms_statements():
    actions = _policy_actions(_shared_role_policy())
    assert "s3:PutObject" in actions
    assert "s3:GetBucketLocation" in actions
    assert "kms:GenerateDataKey*" in actions
    assert "kms:Decrypt" in actions
    assert "kms:Encrypt" in actions

"""Phase 8 step 6 preparation: the one-session AWS scripts (ADR 0013, D153, D165, D166). No AWS account needed: the
scripts are checked for syntax and for the properties the go / no-go relies on."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

AWS = Path(__file__).resolve().parents[1] / "deploy" / "aws"
SCRIPTS = ["config.sh", "up.sh", "tunnel.sh", "down.sh"]


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("name", SCRIPTS)
def test_scripts_parse(name):
    assert subprocess.run(["bash", "-n", str(AWS / name)], capture_output=True).returncode == 0


def test_no_inbound_rule_and_the_key_never_in_user_data():
    up = (AWS / "up.sh").read_text()
    assert "authorize-security-group-ingress" not in up                       # D166: no inbound rule, ever
    assert "length(SecurityGroups[0].IpPermissions)" in up                    # and up.sh checks it
    assert up.count("$CREDIT_RISK_API_KEY") == 1 and "put-parameter" in up    # the key goes to Parameter Store only
    user_data = up.split("<<UD", 1)[1].split("\nUD\n", 1)[0]
    assert "CREDIT_RISK_API_KEY=\"\\$KEY\"" in user_data and "get-parameter" in user_data
    assert "-p 127.0.0.1:8000:8000" in user_data                             # bound to the instance itself
    assert "awslogs" in user_data and "HttpTokens=required" in up             # D165 log; IMDSv2 only
    assert "@$DIGEST" in up or "IMAGE_REF=\"$REG/$REPO@$DIGEST\"" in up        # the image by digest


def test_down_deletes_everything_up_creates():
    up, down = (AWS / "up.sh").read_text(), (AWS / "down.sh").read_text()
    pairs = {"create-budget": "delete-budget", "put-parameter": "delete-parameter",
             "create-repository": "delete-repository", "create-log-group": "delete-log-group",
             "create-role": "delete-role", "put-role-policy": "delete-role-policy",
             "attach-role-policy": "detach-role-policy", "create-instance-profile": "delete-instance-profile",
             "add-role-to-instance-profile": "remove-role-from-instance-profile",
             "create-security-group": "delete-security-group", "run-instances": "terminate-instances",
             "put-retention-policy": "delete-log-group"}
    created = set(re.findall(r"aws \w+ ([a-z-]+)", up))
    assert {c for c in created if c.startswith(("create-", "put-", "attach-", "add-", "run-"))} <= set(pairs)
    assert all(d in down for d in pairs.values())
    assert "--dry-run" in down and "nothing left" in down


def _allowed_actions() -> set[str]:
    import json
    policy = json.loads((AWS / "operator-policy.json").read_text())
    out = set()
    for s in policy["Statement"]:
        if s["Effect"] == "Allow":
            out |= {s["Action"]} if isinstance(s["Action"], str) else set(s["Action"])
    return out


def test_operator_policy_allows_every_call_the_scripts_and_runbook_make():
    """The operator's least-privilege policy (deploy/aws/operator-policy.json): every `aws <service> <command>` in
    up.sh, down.sh, tunnel.sh and the runbook maps to an allowed action, so a session cannot stop halfway on a
    missing permission that a test could have caught."""
    special = {("ecr", "get-login-password"): "ecr:GetAuthorizationToken", ("ssm", "start-session"): "ssm:StartSession",
               ("logs", "tail"): "logs:FilterLogEvents", ("budgets", "create-budget"): "budgets:ModifyBudget",
               ("budgets", "delete-budget"): "budgets:ModifyBudget", ("budgets", "describe-budget"): "budgets:ViewBudget"}
    text = "".join((AWS / f).read_text() for f in ("up.sh", "down.sh", "tunnel.sh"))
    text += (AWS.parents[1] / "docs" / "28_aws_runbook.md").read_text()
    allowed = _allowed_actions()
    calls = set(re.findall(r"\baws (ec2|ecr|ssm|logs|iam|budgets|sts) (wait )?([a-z-]+)", text))
    assert len(calls) > 30
    missing = []
    for svc, wait, cmd in calls:
        if svc == "sts":
            continue                                  # GetCallerIdentity needs no permission
        if wait:
            action = "ec2:DescribeInstances"
        else:
            action = special.get((svc, cmd)) or f"{svc}:" + "".join(w.capitalize() for w in cmd.split("-"))
        if action not in allowed and not (action.startswith("ec2:Describe") and "ec2:Describe*" in allowed):
            missing.append(f"aws {svc} {cmd} -> {action}")
    assert not missing, missing
    push = {"ecr:InitiateLayerUpload", "ecr:UploadLayerPart", "ecr:CompleteLayerUpload", "ecr:PutImage",
            "ecr:BatchCheckLayerAvailability"}                                      # what `docker push` calls
    assert push <= allowed
    tags = {"iam:TagRole", "iam:TagInstanceProfile", "ecr:TagResource", "ssm:AddTagsToResource", "logs:TagResource"}
    assert tags <= allowed                                                          # create calls with --tags


def test_operator_policy_guards():
    import json
    policy = json.loads((AWS / "operator-policy.json").read_text())
    denies = [s for s in policy["Statement"] if s["Effect"] == "Deny"]
    assert any(s["Condition"]["StringNotEquals"].get("aws:RequestedRegion") == "ca-central-1" for s in denies)
    assert any("ec2:InstanceType" in s["Condition"]["StringNotEquals"] for s in denies)
    assert "*" not in _allowed_actions() and not any(a.endswith(":*") for a in _allowed_actions())
    assert len(json.dumps(policy, separators=(",", ":"))) < 6144                   # IAM managed-policy size limit

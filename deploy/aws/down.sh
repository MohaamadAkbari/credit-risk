#!/usr/bin/env bash
# Delete everything up.sh creates (D153, D166), whatever state it is in, then check that nothing is left.
#   deploy/aws/down.sh --dry-run   list what exists and would be deleted; delete nothing
#   deploy/aws/down.sh             delete it all, then list anything left (exit 1 if something is)
set -uo pipefail
cd "$(dirname "$0")/../.."
source deploy/aws/config.sh
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
ACCOUNT=$(aws sts get-caller-identity --query Account --output text) || exit 1
do_() { if [ "$DRY" = 1 ]; then echo "  would: $*"; else echo "  + $*"; "$@" >/dev/null 2>&1 || echo "    (did not succeed)"; fi; }
DENIED=$(mktemp)
q() {   # a read; an AccessDenied is reported (to stderr) and remembered, so a dry run cannot pass on missing rights
  local err; err=$(mktemp)
  "$@" 2>"$err" || true
  if grep -qiE "AccessDenied|UnauthorizedOperation|not authorized" "$err"; then
    echo "  NO PERMISSION for: ${*:2:2} ($(grep -oE 'perform: [a-z0-9-]+:[A-Za-z]+' "$err" | head -1 | cut -c10-))" >&2; echo x >> "$DENIED"
  fi
  rm -f "$err"
}

instances() { q aws ec2 describe-instances --filters "Name=tag:Project,Values=$TAG_VAL" \
  "Name=instance-state-name,Values=pending,running,stopping,stopped,shutting-down" \
  --query 'Reservations[].Instances[].InstanceId' --output text; }
sg() { q aws ec2 describe-security-groups --filters "Name=group-name,Values=$SG_NAME" --query 'SecurityGroups[].GroupId' --output text; }
role() { q aws iam get-role --role-name "$ROLE" --query Role.RoleName --output text; }
profile() { q aws iam get-instance-profile --instance-profile-name "$PROFILE" --query InstanceProfile.InstanceProfileName --output text; }
repo() { q aws ecr describe-repositories --repository-names "$REPO" --query 'repositories[0].repositoryName' --output text; }
loggroup() { q aws logs describe-log-groups --log-group-name-prefix "$LOG_GROUP" --query 'logGroups[0].logGroupName' --output text; }
param() { q aws ssm get-parameter --name "$PARAM" --query Parameter.Name --output text; }
budget() { q aws budgets describe-budget --account-id "$ACCOUNT" --budget-name "$BUDGET" --query Budget.BudgetName --output text; }
has() { [ -n "$1" ] && [ "$1" != "None" ]; }

echo "Region $REGION, account $ACCOUNT$([ "$DRY" = 1 ] && echo ', dry run: nothing is deleted')"
IDS=$(instances); if has "$IDS"; then echo "instances: $IDS"; do_ aws ec2 terminate-instances --instance-ids $IDS
  [ "$DRY" = 0 ] && aws ec2 wait instance-terminated --instance-ids $IDS; fi
S=$(sg); if has "$S"; then echo "security group: $S"
  if [ "$DRY" = 1 ]; then do_ aws ec2 delete-security-group --group-id "$S"
  else for i in 1 2 3 4 5 6; do aws ec2 delete-security-group --group-id "$S" >/dev/null 2>&1 && { echo "  + deleted $S"; break; }
    echo "  the instance's network interface is still being released; retrying in 10 s"; sleep 10; done; fi; fi
if has "$(profile)"; then echo "instance profile: $PROFILE"
  do_ aws iam remove-role-from-instance-profile --instance-profile-name "$PROFILE" --role-name "$ROLE"
  do_ aws iam delete-instance-profile --instance-profile-name "$PROFILE"; fi
if has "$(role)"; then echo "role: $ROLE"
  do_ aws iam detach-role-policy --role-name "$ROLE" --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
  do_ aws iam detach-role-policy --role-name "$ROLE" --policy-arn arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly
  do_ aws iam delete-role-policy --role-name "$ROLE" --policy-name "$TAG_VAL-runtime"
  do_ aws iam delete-role --role-name "$ROLE"; fi
if has "$(repo)"; then echo "ECR repository: $REPO"; do_ aws ecr delete-repository --repository-name "$REPO" --force; fi
if has "$(loggroup)"; then echo "log group: $LOG_GROUP"; do_ aws logs delete-log-group --log-group-name "$LOG_GROUP"; fi
if has "$(param)"; then echo "parameter: $PARAM"; do_ aws ssm delete-parameter --name "$PARAM"; fi
if has "$(budget)"; then echo "budget: $BUDGET"; do_ aws budgets delete-budget --account-id "$ACCOUNT" --budget-name "$BUDGET"; fi
if [ -s "$DENIED" ]; then rm -f "$DENIED"; echo "Some reads were refused: fix the operator policy before going on." >&2; exit 1; fi
rm -f "$DENIED"
[ "$DRY" = 1 ] && { echo "Dry run done: every read was allowed."; exit 0; }
rm -f "$STATE"

echo "Check:"
LEFT=0
for what in instances sg profile role repo loggroup param budget; do
  v=$($what); if has "$v"; then echo "  LEFT: $what $v"; LEFT=1; fi
done
if [ "$LEFT" = 0 ]; then echo "  nothing left: the demo costs nothing more"; else echo "  something is left: run down.sh again, or delete it in the console" >&2; exit 1; fi

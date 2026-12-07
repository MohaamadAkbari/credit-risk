#!/usr/bin/env bash
# Create the one-session demonstration (ADR 0013, D166): budget alarm, the API key in Parameter Store, the image in a
# private ECR repository, a CloudWatch log group (7 days), an instance role, a security group with NO inbound rule,
# and one t4g.small instance running the registered image, reachable only through a Systems Manager tunnel.
# Run from the repository root after `make image`. Undo everything with deploy/aws/down.sh.
set -euo pipefail
cd "$(dirname "$0")/../.."
source deploy/aws/config.sh
: "${CREDIT_RISK_API_KEY:?set CREDIT_RISK_API_KEY, the service key, first}"
: "${BUDGET_EMAIL:?set BUDGET_EMAIL, the address for the budget alarm, first}"
if [ -s "$STATE" ]; then echo "$STATE exists: the demo is already up. Run deploy/aws/down.sh first." >&2; exit 1; fi

ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
BUNDLE=$(python3 -c "import json; print(json.load(open('build/bundle/manifest.json'))['bundle_id'])")
LOCAL_IMAGE="credit-risk-service:$BUNDLE"
docker image inspect "$LOCAL_IMAGE" >/dev/null || { echo "no $LOCAL_IMAGE: run make image first" >&2; exit 1; }
ARCH=$(docker image inspect --format '{{.Architecture}}' "$LOCAL_IMAGE")
[ "$ARCH" = "arm64" ] || { echo "$LOCAL_IMAGE is $ARCH; the instance is arm64 (Graviton)" >&2; exit 1; }
echo "account $ACCOUNT, region $REGION, image $LOCAL_IMAGE ($ARCH)"
record() { echo "$1=$2" >> "$STATE"; }
: > "$STATE"
record REGION "$REGION"
TAGS_KV="Key=Project,Value=$TAG_VAL"

echo "1/8 budget alarm: US\$$BUDGET_USD a month for the whole account, to $BUDGET_EMAIL"
SUB="[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"$BUDGET_EMAIL\"}]"
aws budgets create-budget --account-id "$ACCOUNT" \
  --budget "{\"BudgetName\":\"$BUDGET\",\"BudgetLimit\":{\"Amount\":\"$BUDGET_USD\",\"Unit\":\"USD\"},\"TimeUnit\":\"MONTHLY\",\"BudgetType\":\"COST\"}" \
  --notifications-with-subscribers "[{\"Notification\":{\"NotificationType\":\"ACTUAL\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":50,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":$SUB},{\"Notification\":{\"NotificationType\":\"FORECASTED\",\"ComparisonOperator\":\"GREATER_THAN\",\"Threshold\":100,\"ThresholdType\":\"PERCENTAGE\"},\"Subscribers\":$SUB}]"
record BUDGET "$BUDGET"

echo "2/8 the API key as a SecureString parameter"
aws ssm put-parameter --name "$PARAM" --type SecureString --value "$CREDIT_RISK_API_KEY" --tags "$TAGS_KV" >/dev/null
record PARAM "$PARAM"

echo "3/8 private ECR repository and push"
aws ecr create-repository --repository-name "$REPO" --image-scanning-configuration scanOnPush=true \
  --tags "$TAGS_KV" >/dev/null
record REPO "$REPO"
REG="$ACCOUNT.dkr.ecr.$REGION.amazonaws.com"
aws ecr get-login-password | docker login --username AWS --password-stdin "$REG"
docker tag "$LOCAL_IMAGE" "$REG/$REPO:$BUNDLE"
docker push "$REG/$REPO:$BUNDLE"
DIGEST=$(aws ecr describe-images --repository-name "$REPO" --image-ids "imageTag=$BUNDLE" \
  --query 'imageDetails[0].imageDigest' --output text)
IMAGE_REF="$REG/$REPO@$DIGEST"
record IMAGE "$IMAGE_REF"

echo "4/8 CloudWatch log group, $LOG_DAYS days"
aws logs create-log-group --log-group-name "$LOG_GROUP" --tags "Project=$TAG_VAL"
aws logs put-retention-policy --log-group-name "$LOG_GROUP" --retention-in-days "$LOG_DAYS"
record LOG_GROUP "$LOG_GROUP"

echo "5/8 instance role: Systems Manager, ECR read, this log group, this parameter"
aws iam create-role --role-name "$ROLE" --tags "$TAGS_KV" --assume-role-policy-document \
  '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
record ROLE "$ROLE"
aws iam attach-role-policy --role-name "$ROLE" --policy-arn arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore
aws iam attach-role-policy --role-name "$ROLE" --policy-arn arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly
aws iam put-role-policy --role-name "$ROLE" --policy-name "$TAG_VAL-runtime" --policy-document "{
  \"Version\":\"2012-10-17\",\"Statement\":[
   {\"Effect\":\"Allow\",\"Action\":[\"logs:CreateLogStream\",\"logs:PutLogEvents\",\"logs:DescribeLogStreams\"],
    \"Resource\":\"arn:aws:logs:$REGION:$ACCOUNT:log-group:$LOG_GROUP:*\"},
   {\"Effect\":\"Allow\",\"Action\":\"ssm:GetParameter\",\"Resource\":\"arn:aws:ssm:$REGION:$ACCOUNT:parameter$PARAM\"},
   {\"Effect\":\"Allow\",\"Action\":\"kms:Decrypt\",\"Resource\":\"*\",
    \"Condition\":{\"StringEquals\":{\"kms:ViaService\":\"ssm.$REGION.amazonaws.com\"}}}]}"
aws iam create-instance-profile --instance-profile-name "$PROFILE" --tags "$TAGS_KV" >/dev/null
record PROFILE "$PROFILE"
aws iam add-role-to-instance-profile --instance-profile-name "$PROFILE" --role-name "$ROLE"

echo "6/8 security group with no inbound rule, in the default VPC"
VPC=$(aws ec2 describe-vpcs --filters Name=is-default,Values=true --query 'Vpcs[0].VpcId' --output text)
[ "$VPC" != "None" ] || { echo "no default VPC in $REGION" >&2; exit 1; }
SG_ID=$(aws ec2 create-security-group --group-name "$SG_NAME" --vpc-id "$VPC" \
  --description "p01 credit risk demo: no inbound rule, reached through Systems Manager" \
  --tag-specifications "ResourceType=security-group,Tags=[{$TAGS_KV}]" --query GroupId --output text)
record SG_ID "$SG_ID"
INBOUND=$(aws ec2 describe-security-groups --group-ids "$SG_ID" --query 'length(SecurityGroups[0].IpPermissions)' --output text)
[ "$INBOUND" = "0" ] || { echo "the security group has inbound rules" >&2; exit 1; }

echo "7/8 start-up script: Docker, the image by digest, the key from Parameter Store, logs to CloudWatch"
AMI=$(aws ssm get-parameter --name /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-arm64 \
  --query Parameter.Value --output text)
USERDATA=$(mktemp)
cat > "$USERDATA" <<UD
#!/bin/bash
set -euo pipefail
dnf install -y docker
systemctl enable --now docker
aws ecr get-login-password --region $REGION | docker login --username AWS --password-stdin $REG
KEY=\$(aws ssm get-parameter --region $REGION --name $PARAM --with-decryption --query Parameter.Value --output text)
docker run -d --name crs --restart unless-stopped -p 127.0.0.1:8000:8000 \\
  -e CREDIT_RISK_API_KEY="\$KEY" -e CREDIT_RISK_WORKERS=$WORKERS -v crs-data:/data \\
  --log-driver awslogs --log-opt awslogs-region=$REGION --log-opt awslogs-group=$LOG_GROUP \\
  --log-opt awslogs-stream=service $IMAGE_REF
UD

echo "8/8 one $INSTANCE_TYPE instance (IMDSv2 only)"
for attempt in 1 2 3 4 5 6; do
  if ID=$(aws ec2 run-instances --image-id "$AMI" --instance-type "$INSTANCE_TYPE" \
      --iam-instance-profile "Name=$PROFILE" --security-group-ids "$SG_ID" \
      --metadata-options HttpTokens=required,HttpEndpoint=enabled \
      --user-data "file://$USERDATA" \
      --tag-specifications "ResourceType=instance,Tags=[{$TAGS_KV},{Key=Name,Value=$NAME}]" \
                           "ResourceType=volume,Tags=[{$TAGS_KV}]" \
      --query 'Instances[0].InstanceId' --output text 2>/tmp/run-instances.err); then break; fi
  echo "  the instance profile is not visible yet (IAM takes a few seconds); retrying in 10 s"
  sleep 10
done
rm -f "$USERDATA"
[ -n "${ID:-}" ] || { cat /tmp/run-instances.err >&2; exit 1; }
record INSTANCE_ID "$ID"
aws ec2 wait instance-running --instance-ids "$ID"
echo "  $ID running; waiting for Systems Manager (up to 5 minutes)"
for i in $(seq 1 30); do
  PING=$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$ID" \
    --query 'InstanceInformationList[0].PingStatus' --output text 2>/dev/null || true)
  [ "$PING" = "Online" ] && break
  sleep 10
done
[ "$PING" = "Online" ] || { echo "Systems Manager does not see $ID yet; wait a minute, then run tunnel.sh" >&2; }
SESSION=reports/aws_session.md
[ -s "$SESSION" ] || printf '# Phase 8 step 6: AWS sessions (D166)\n\n| Started (UTC) | Region | Instance | Image (private ECR, by digest) | Bundle |\n|---|---|---|---|---|\n' > "$SESSION"
echo "| $(date -u +%Y-%m-%dT%H:%MZ) | $REGION | $INSTANCE_TYPE, $WORKERS workers | \`$REPO@$DIGEST\` | $BUNDLE |" >> "$SESSION"
echo "Up. Image $IMAGE_REF on $ID (recorded in $SESSION). Next: deploy/aws/tunnel.sh in another terminal."

# Settings of the one-session AWS demonstration (ADR 0013, D166). Sourced by up.sh, tunnel.sh and down.sh.
# Every resource is named below and tagged Project=p01-credit-risk, so down.sh can find and delete all of it.
REGION="${AWS_REGION:-ca-central-1}"
TAG_VAL="p01-credit-risk"
NAME="p01-credit-risk-demo"
INSTANCE_TYPE="${INSTANCE_TYPE:-t4g.xlarge}"    # Graviton (arm64), 4 vCPUs (D167; D166 had t4g.small, 2 vCPUs)
WORKERS="${WORKERS:-4}"                         # one per vCPU (D149): the setting that passed on the Mac
REPO="credit-risk-service"                      # private ECR repository (D152)
LOG_GROUP="/p01-credit-risk/service"            # CloudWatch Logs: the log of record (D165)
LOG_DAYS=7
PARAM="/p01-credit-risk/api-key"                # the API key, as a SecureString parameter (never in the image or user data)
ROLE="p01-credit-risk-ec2"
PROFILE="p01-credit-risk-ec2"
SG_NAME="p01-credit-risk-no-inbound"            # a security group with no inbound rule (D166)
BUDGET="p01-credit-risk-demo"
BUDGET_USD="${BUDGET_USD:-5}"                   # monthly cost alarm for the whole account (D166 default)
LOCAL_PORT="${LOCAL_PORT:-8080}"                # the tunnel's end on the Mac
STATE="deploy/aws/.state"                       # ids of what up.sh created (not committed)
export AWS_REGION="$REGION" AWS_DEFAULT_REGION="$REGION" AWS_PAGER=""

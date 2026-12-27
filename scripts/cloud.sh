#!/usr/bin/env bash
# The contract checker command line, running in AWS, in this terminal.
# Usage: scripts/cloud.sh [pdf or folder ...]    (default: inbox/)
# Needs a logged-in AWS CLI and the Session Manager plugin. Model calls cost money.
set -euo pipefail
cd "$(dirname "$0")/.."
export AWS_REGION="${AWS_REGION:-ap-south-1}"
STACK="${STACK:-contract-checker}"
command -v session-manager-plugin >/dev/null || { echo "Install the AWS Session Manager plugin first." >&2; exit 1; }

stack() { aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].$1" --output text; }
out() { stack "Outputs[?OutputKey=='$1'].OutputValue | [0]"; }
CLUSTER=$(out ClusterName); TASKDEF=$(out TaskDefinitionArn); GROUP=$(out SecurityGroupId)
BUCKET=$(out DocumentsBucket); LOGS=$(out LogGroup)
SUBNETS=$(stack "Parameters[?ParameterKey=='SubnetIds'].ParameterValue | [0]")

PREFIX="sessions/$(date +%Y%m%d-%H%M%S)/"
[ $# -gt 0 ] || set -- inbox
for path in "$@"; do
  if [ -d "$path" ]; then
    aws s3 cp "$path" "s3://$BUCKET/${PREFIX}inbox/" --recursive --exclude '*' --include '*.pdf' --only-show-errors
  else
    aws s3 cp "$path" "s3://$BUCKET/${PREFIX}inbox/" --only-show-errors
  fi
done

echo "Starting a session (about a minute)..."
TASK=$(aws ecs run-task --cluster "$CLUSTER" --task-definition "$TASKDEF" --launch-type FARGATE \
  --enable-execute-command \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNETS],securityGroups=[$GROUP],assignPublicIp=ENABLED}" \
  --overrides "{\"containerOverrides\":[{\"name\":\"app\",\"command\":[\"-m\",\"contract_checker.session\"],\"environment\":[{\"name\":\"SESSION_PREFIX\",\"value\":\"$PREFIX\"}]}]}" \
  --query 'tasks[0].taskArn' --output text)
ID=${TASK##*/}
trap 'echo "Stopping the session..."; aws ecs stop-task --cluster "$CLUSTER" --task "$TASK" --query task.desiredStatus --output text' EXIT
aws ecs wait tasks-running --cluster "$CLUSTER" --tasks "$TASK"

ready=""
for _ in $(seq 60); do
  agent=$(aws ecs describe-tasks --cluster "$CLUSTER" --tasks "$TASK" \
    --query 'tasks[0].containers[0].managedAgents[0].lastStatus' --output text)
  log=$(aws logs get-log-events --log-group-name "$LOGS" --log-stream-name "app/app/$ID" \
    --query 'events[].message' --output text 2>/dev/null || true)
  if [ "$agent" = RUNNING ] && [[ "$log" == *session.ready* ]]; then ready=yes; break; fi
  sleep 5
done
[ -n "$ready" ] || { echo "The session did not become ready. See log stream app/app/$ID in $LOGS." >&2; exit 1; }

aws ecs execute-command --cluster "$CLUSTER" --task "$TASK" --container app --interactive \
  --command "/opt/venv/bin/python -m contract_checker.chat"

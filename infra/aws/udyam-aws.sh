#!/usr/bin/env bash
# Udyam Digital on AWS: build, push, deploy, operate, and tear down.
#
#   ALERT_EMAIL=you@example.com infra/aws/udyam-aws.sh deploy   # first deploy (≈10-15 min, CloudFront)
#   EDGE_MODE=direct ALERT_EMAIL=... infra/aws/udyam-aws.sh deploy  # no CloudFront (≈5 min)
#   infra/aws/udyam-aws.sh release     # rebuild image + roll the instance (≈3 min)
#   infra/aws/udyam-aws.sh status      # URL, instance state, health
#   infra/aws/udyam-aws.sh pause       # stop the instance to save credits (EBS + IP kept)
#   infra/aws/udyam-aws.sh resume      # start it again
#   infra/aws/udyam-aws.sh logs        # tail container logs via SSM
#   GEMINI_API_KEY=... infra/aws/udyam-aws.sh set-llm gemini   # or bedrock|anthropic|local_nlu|none: switch advisor provider live
#   infra/aws/udyam-aws.sh destroy     # delete everything (stack, ECR repo, SSM params)
#
# Env vars: AWS_REGION (default ap-south-1), STACK (default udyam-digital),
#   ALERT_EMAIL (deploy), LLM_PROVIDER (none|bedrock|anthropic|gemini|local_nlu, default none: pass it on every deploy;
#   local_nlu = on-host fine-tuned encoder, no key, no network: build the image after `make nlu-train` so backend/var/ml/nlu_onnx is baked in),
#   INSTANCE_TYPE (t3.small|t3.medium|t3.large|c7i-flex.large, default t3.small;
#   accounts on the AWS Free plan can only launch t3.small or c7i-flex.large of these),
#   MONTHLY_BUDGET_USD (default 50), ANTHROPIC_API_KEY / GEMINI_API_KEY (optional, stored in SSM),
#   EDGE_MODE (cloudfront|direct; default: the existing stack's mode, cloudfront for a new stack; direct = Caddy + Let's Encrypt on
#   https://<ip>.sslip.io for accounts that AWS has not yet verified for CloudFront).
# Requires: aws CLI v2 (configured), docker (with buildx), openssl, curl.
set -euo pipefail

REGION="${AWS_REGION:-ap-south-1}"
STACK="${STACK:-udyam-digital}"
REPO="udyam-digital"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TEMPLATE="$ROOT/infra/aws/cloudformation.yaml"

# stderr, so progress stays visible inside $(build_and_push) whose stdout is the image URI
log() { printf '\033[1;31m▸\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }
aws_() { aws --region "$REGION" "$@"; }

require() {
  command -v aws >/dev/null || die "aws CLI v2 not found (https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)"
  command -v docker >/dev/null || die "docker not found"
  aws_ sts get-caller-identity >/dev/null || die "AWS credentials not configured (run: aws configure)"
}

account() { aws_ sts get-caller-identity --query Account --output text; }
registry() { echo "$(account).dkr.ecr.${REGION}.amazonaws.com"; }
output() { aws_ cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text 2>/dev/null; }
param_exists() { aws_ ssm get-parameter --name "$1" >/dev/null 2>&1; }
put_secret() { aws_ ssm put-parameter --name "$1" --type SecureString --value "$2" --overwrite >/dev/null; }
put_param() { aws_ ssm put-parameter --name "$1" --type String --value "$2" --overwrite >/dev/null; }

build_and_push() {
  local reg tag image
  reg="$(registry)"
  tag="$(date +%Y%m%d-%H%M%S)"
  image="$reg/$REPO:$tag"
  if ! aws_ ecr describe-repositories --repository-names "$REPO" >/dev/null 2>&1; then
    log "Creating ECR repository $REPO"
    aws_ ecr create-repository --repository-name "$REPO" \
      --image-scanning-configuration scanOnPush=true >/dev/null
    aws_ ecr put-lifecycle-policy --repository-name "$REPO" --lifecycle-policy-text \
      '{"rules":[{"rulePriority":1,"description":"keep last 5","selection":{"tagStatus":"any","countType":"imageCountMoreThan","countNumber":5},"action":{"type":"expire"}}]}' >/dev/null
  fi
  log "Building image $image (linux/amd64)"
  aws_ ecr get-login-password | docker login --username AWS --password-stdin "$reg" >/dev/null
  docker build --platform linux/amd64 -t "$image" "$ROOT" >&2
  log "Pushing image (first push uploads ~430 MB)"
  docker push "$image" >&2
  echo "$image"
}

ensure_secrets() {
  param_exists /udyam/admin_token || put_secret /udyam/admin_token "$(openssl rand -hex 16)"
  param_exists /udyam/pii_hash_salt || put_secret /udyam/pii_hash_salt "$(openssl rand -hex 32)"
  param_exists /udyam/encryption_key || put_secret /udyam/encryption_key "$(openssl rand 32 | base64 | tr '+/' '-_')"
  if [ -n "${ANTHROPIC_API_KEY:-}" ]; then
    put_secret /udyam/anthropic_api_key "$ANTHROPIC_API_KEY"
    log "Stored ANTHROPIC_API_KEY in SSM (/udyam/anthropic_api_key)"
  fi
  if [ -n "${GEMINI_API_KEY:-}" ]; then
    put_secret /udyam/gemini_api_key "$GEMINI_API_KEY"
    log "Stored GEMINI_API_KEY in SSM (/udyam/gemini_api_key)"
  fi
}

restart_instance_service() {
  local iid cmd
  iid="$(output InstanceId)"
  [ -n "$iid" ] || die "stack has no InstanceId output"
  log "Waiting for SSM agent on $iid"
  for _ in $(seq 1 60); do
    if [ "$(aws_ ssm describe-instance-information --filters "Key=InstanceIds,Values=$iid" --query 'length(InstanceInformationList)' --output text)" = "1" ]; then break; fi
    sleep 5
  done
  log "Restarting the app service on the instance"
  # Stop Caddy first so port 80 is free whichever edge mode the app comes back in.
  cmd="$(aws_ ssm send-command --instance-ids "$iid" --document-name AWS-RunShellScript \
    --parameters '{"commands":["systemctl stop caddy.service","systemctl restart udyam.service","systemctl start caddy.service","for i in $(seq 1 30); do systemctl is-active -q udyam.service && break; sleep 2; done","systemctl is-active udyam.service"]}' \
    --query Command.CommandId --output text)"
  aws_ ssm wait command-executed --command-id "$cmd" --instance-id "$iid" || true
}

# Checks the public URL from the instance itself, which bypasses filters on this machine's network.
remote_healthy() {
  local iid cmd out
  iid="$(output InstanceId)"
  cmd="$(aws_ ssm send-command --instance-ids "$iid" --document-name AWS-RunShellScript \
    --parameters "{\"commands\":[\"curl -fsS --max-time 10 -o /dev/null $1/api/v1/health && echo OK\"]}" \
    --query Command.CommandId --output text 2>/dev/null)" || return 1
  aws_ ssm wait command-executed --command-id "$cmd" --instance-id "$iid" >/dev/null 2>&1 || true
  out="$(aws_ ssm get-command-invocation --command-id "$cmd" --instance-id "$iid" --query StandardOutputContent --output text 2>/dev/null || true)"
  [ "$(echo "$out" | tr -d '[:space:]')" = "OK" ]
}

wait_healthy() {
  local url="$1" i
  log "Waiting for $url/api/v1/health (first deploy: CloudFront ~10 min, or ~1 min for the direct-mode certificate)"
  for i in $(seq 1 120); do
    if curl -fsS --max-time 10 "$url/api/v1/health" >/dev/null 2>&1; then
      log "Healthy ✓"; return 0
    fi
    if [ $((i % 6)) -eq 0 ] && remote_healthy "$url"; then
      log "Healthy from the internet ✓ (this machine can't reach it: a local firewall or proxy is blocking $url)"
      return 0
    fi
    sleep 10
  done
  die "app did not become healthy; check: $0 logs"
}

cmd_deploy() {
  require
  : "${ALERT_EMAIL:?Set ALERT_EMAIL=you@example.com for budget alerts}"
  local image pl url st
  # Refuse before touching SSM: the running instance reads those parameters on every restart.
  st="$(aws_ cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].StackStatus' --output text 2>/dev/null || true)"
  case "$st" in *_IN_PROGRESS) die "stack $STACK is busy ($st); wait until '$0 status' works, then re-run";; esac
  ensure_secrets
  image="$(build_and_push | tail -n1)"
  put_param /udyam/image_uri "$image"
  put_param /udyam/llm_provider "${LLM_PROVIDER:-none}"
  # Default: keep the existing stack's edge mode; cloudfront for a new stack.
  local edge="${EDGE_MODE:-}"
  if [ -z "$edge" ] && [ -n "$st" ] && [ "$st" != "ROLLBACK_COMPLETE" ]; then
    edge="$(aws_ cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Parameters[?ParameterKey=='EdgeMode'].ParameterValue | [0]" --output text 2>/dev/null || true)"
  fi
  case "$edge" in cloudfront|direct) ;; ""|None) edge=cloudfront ;; *) die "EDGE_MODE must be cloudfront or direct";; esac
  # A new instance reads /udyam/edge_mode at first boot, so set it up front for a create. For an
  # update, set it only after the stack update succeeds: a rolled-back update (e.g. CloudFront still
  # blocked) must not leave the running instance pointed at the other mode on its next restart.
  if [ -z "$st" ] || [ "$st" = "ROLLBACK_COMPLETE" ]; then put_param /udyam/edge_mode "$edge"; fi
  pl="$(aws_ ec2 describe-managed-prefix-lists --filters Name=prefix-list-name,Values=com.amazonaws.global.cloudfront.origin-facing --query 'PrefixLists[0].PrefixListId' --output text)"
  [ -n "$pl" ] && [ "$pl" != "None" ] || die "could not find the CloudFront origin-facing prefix list in $REGION"
  # A failed first create leaves ROLLBACK_COMPLETE (no resources), which blocks any update.
  if [ "$(aws_ cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].StackStatus' --output text 2>/dev/null)" = "ROLLBACK_COMPLETE" ]; then
    log "Removing the rolled-back stack $STACK from the previous failed attempt"
    aws_ cloudformation delete-stack --stack-name "$STACK"
    aws_ cloudformation wait stack-delete-complete --stack-name "$STACK"
  fi
  log "Deploying CloudFormation stack $STACK in $REGION (instance ${INSTANCE_TYPE:-t3.small}, edge $edge; CloudFront takes 5-15 min)"
  aws_ cloudformation deploy --stack-name "$STACK" --template-file "$TEMPLATE" \
    --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
    --parameter-overrides \
      ImageUri="$image" CloudFrontPrefixListId="$pl" \
      LlmProvider="${LLM_PROVIDER:-none}" AlertEmail="$ALERT_EMAIL" EdgeMode="$edge" \
      InstanceType="${INSTANCE_TYPE:-t3.small}" MonthlyBudgetUsd="${MONTHLY_BUDGET_USD:-50}"
  url="$(output AppUrl)"
  put_param /udyam/edge_mode "$edge"
  put_param /udyam/public_base_url "$url"
  restart_instance_service
  wait_healthy "$url"
  cmd_status
  log "Admin token for the demo console: aws ssm get-parameter --region $REGION --name /udyam/admin_token --with-decryption --query Parameter.Value --output text"
  log "Confirm the AWS Budgets email subscription sent to $ALERT_EMAIL."
}

cmd_release() {
  require
  local image
  image="$(build_and_push | tail -n1)"
  put_param /udyam/image_uri "$image"
  restart_instance_service
  wait_healthy "$(output AppUrl)"
}

cmd_status() {
  local iid url state
  iid="$(output InstanceId)"; url="$(output AppUrl)"
  state="$(aws_ ec2 describe-instances --instance-ids "$iid" --query 'Reservations[0].Instances[0].State.Name' --output text 2>/dev/null || echo unknown)"
  echo "Stack:    $STACK ($REGION)"
  echo "URL:      $url"
  echo "Instance: $iid ($state)"
  echo -n "Health:   "
  if ! curl -fsS --max-time 10 "$url/api/v1/health" 2>/dev/null; then
    if [ "$state" = "running" ] && remote_healthy "$url"; then
      echo "OK from the internet (blocked from this machine's network)"
    else
      echo "unreachable"
    fi
  fi
  echo
}

cmd_pause() { local iid; iid="$(output InstanceId)"; aws_ ec2 stop-instances --instance-ids "$iid" >/dev/null; log "Stopping $iid (compute billing stops; EBS + public IP still billed ≈ \$5/month)"; }
cmd_resume() { local iid; iid="$(output InstanceId)"; aws_ ec2 start-instances --instance-ids "$iid" >/dev/null; aws_ ec2 wait instance-running --instance-ids "$iid"; wait_healthy "$(output AppUrl)"; }

cmd_logs() {
  local iid cmd
  iid="$(output InstanceId)"
  cmd="$(aws_ ssm send-command --instance-ids "$iid" --document-name AWS-RunShellScript \
    --parameters 'commands=["docker logs --tail 200 udyam 2>&1"]' --query Command.CommandId --output text)"
  aws_ ssm wait command-executed --command-id "$cmd" --instance-id "$iid" || true
  aws_ ssm get-command-invocation --command-id "$cmd" --instance-id "$iid" --query StandardOutputContent --output text
}

# Instances created before Gemini support wrote prestart.sh at first boot without the
# /udyam/gemini_api_key line; add it once so the key reaches the container.
add_gemini_key_line() {
  local iid cmd b64
  iid="$(output InstanceId)"
  b64="$(base64 <<'SH' | tr -d '\n'
f=/opt/udyam/prestart.sh
grep -q /udyam/gemini_api_key "$f" || sed -i '/\/udyam\/llm_provider/i v=$(get /udyam/gemini_api_key); [ -n "$v" ] && echo "GEMINI_API_KEY=$v"' "$f"
SH
)"
  cmd="$(aws_ ssm send-command --instance-ids "$iid" --document-name AWS-RunShellScript \
    --parameters "{\"commands\":[\"echo $b64 | base64 -d | bash\"]}" --query Command.CommandId --output text)"
  aws_ ssm wait command-executed --command-id "$cmd" --instance-id "$iid" || true
}

cmd_set_llm() {
  local p="${1:-}"
  case "$p" in none|bedrock|anthropic|gemini|local_nlu) ;; *) die "usage: $0 set-llm none|bedrock|anthropic|gemini|local_nlu";; esac
  if [ "$p" = gemini ]; then
    ensure_secrets
    param_exists /udyam/gemini_api_key || die "first time: GEMINI_API_KEY=<Google AI Studio key> $0 set-llm gemini"
    add_gemini_key_line
  fi
  put_param /udyam/llm_provider "$p"
  restart_instance_service
  log "Advisor LLM provider set to $p"
  if [ "$p" = local_nlu ]; then
    log "local_nlu runs on the instance CPU (no key, no network). The running image must have been built with backend/var/ml/nlu_onnx present (make nlu-train, then '$0 release')."
    log "Check '$0 status': the health JSON should show llm.available=true. If it is false the image has no model and the advisor behaves like 'none'."
  fi
}

cmd_destroy() {
  require
  read -r -p "Delete stack $STACK, ECR repo $REPO and /udyam/* parameters in $REGION? [y/N] " ok
  [ "$ok" = "y" ] || die "aborted"
  aws_ cloudformation delete-stack --stack-name "$STACK"
  aws_ cloudformation wait stack-delete-complete --stack-name "$STACK" || true
  aws_ ecr delete-repository --repository-name "$REPO" --force >/dev/null 2>&1 || true
  for p in image_uri llm_provider edge_mode public_base_url admin_token pii_hash_salt encryption_key anthropic_api_key gemini_api_key; do
    aws_ ssm delete-parameter --name "/udyam/$p" >/dev/null 2>&1 || true
  done
  log "Destroyed. No further charges from this stack."
}

case "${1:-}" in
  deploy) cmd_deploy ;;
  release) cmd_release ;;
  status) cmd_status ;;
  pause) cmd_pause ;;
  resume) cmd_resume ;;
  logs) cmd_logs ;;
  set-llm) shift; cmd_set_llm "$@" ;;
  destroy) cmd_destroy ;;
  *) sed -n '2,22p' "$0"; exit 1 ;;
esac

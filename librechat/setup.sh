#!/usr/bin/env bash
# Clones LibreChat, applies the fraud-ops config, and writes LibreChat's .env.
#
# Model settings come from ../.env or your shell (the shell wins):
#   ANTHROPIC_API_KEY   required for Claude in LibreChat (otherwise users enter their own)
#   ANTHROPIC_BASE_URL  optional; used as LibreChat's ANTHROPIC_REVERSE_PROXY (for example a gateway)
#
# Local demo only: this enables open registration without email verification.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
cd "$here"
[ -d LibreChat ] || git clone --depth 1 https://github.com/danny-avila/LibreChat.git
cp librechat.yaml docker-compose.override.yml LibreChat/
cd LibreChat
[ -f .env ] || cp .env.example .env

# Load ../.env without overriding variables already set in the shell.
if [ -f "$root/.env" ]; then
  while IFS='=' read -r key value; do
    [[ "$key" =~ ^[A-Z_][A-Z0-9_]*$ ]] || continue
    [ -n "${!key:-}" ] && continue
    value="${value%\"}"; value="${value#\"}"
    export "$key=$value"
  done < <(grep -E '^[A-Z_][A-Z0-9_]*=' "$root/.env")
fi

upsert() { # upsert KEY VALUE in LibreChat/.env without echoing the value
  local k="$1" v="$2"
  if grep -qE "^#? ?$k=" .env; then
    awk -v k="$k" -v v="$v" 'BEGIN{done=0} $0 ~ "^#? ?"k"=" && !done {print k"="v; done=1; next} {print}' .env > .env.tmp && mv .env.tmp .env
  else
    printf '%s=%s\n' "$k" "$v" >> .env
  fi
}

upsert ANTHROPIC_API_KEY "${ANTHROPIC_API_KEY:-user_provided}"
base="${ANTHROPIC_BASE_URL:-}"
if [ -n "$base" ] && [ "${base%/}" != "https://api.anthropic.com" ]; then
  upsert ANTHROPIC_REVERSE_PROXY "$base"
else
  upsert ANTHROPIC_REVERSE_PROXY ""
fi
upsert ANTHROPIC_MODELS "claude-sonnet-5-5,claude-opus-5-5,claude-haiku-5-5"
upsert PORT "${LIBRECHAT_PORT:-3080}"
upsert SCHEDULES_SINGLE_PROCESS true
upsert ALLOW_REGISTRATION true
upsert ALLOW_EMAIL_LOGIN true
upsert ALLOW_UNVERIFIED_EMAIL_LOGIN true
# LibreChat's own turns are not traced to LangSmith: turning LANGSMITH_TRACING on inside
# LibreChat breaks its chat runs. Our agents trace from Agent Server instead.
upsert LANGSMITH_TRACING false
echo "LibreChat configured. Start it with: (cd $here/LibreChat && docker compose up -d) then open http://localhost:${LIBRECHAT_PORT:-3080}"

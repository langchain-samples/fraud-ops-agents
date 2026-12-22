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
cp librechat.yaml docker-compose.override.yml otel-collector.yaml LibreChat/
mkdir -p LibreChat/langsmith-bridge && cp langsmith-bridge/bridge.py LibreChat/langsmith-bridge/
mkdir -p LibreChat/otel-capture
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
# LibreChat's own agent runs and ratings reach LangSmith through two small services in
# docker-compose.override.yml. LibreChat talks to "Langfuse" at LANGFUSE_BASE_URL, which is
# the bridge: it forwards traces to the OpenTelemetry collector (which renames attributes
# and exports to LangSmith) and turns ratings into LangSmith feedback. The collector doesn't check these keys,
# but LibreChat only enables tracing when they are set.
upsert LANGFUSE_BASE_URL "http://langsmith-bridge:4318"
upsert LANGFUSE_PUBLIC_KEY "pk-lf-collector"
upsert LANGFUSE_SECRET_KEY "sk-lf-collector"
upsert LANGFUSE_TRACING_ENABLED true
# A fixed project ID skips LibreChat's project lookup, which the collector cannot answer.
upsert LANGFUSE_PROJECT_ID "langsmith"
# Include tool outputs in traces (LibreChat redacts them by default).
upsert LANGFUSE_TRACE_TOOL_OUTPUTS true
# Don't use LangChain's own LangSmith tracer inside LibreChat: it breaks LibreChat's chat runs.
upsert LANGSMITH_TRACING false
echo "LibreChat configured. Start it with: (cd $here/LibreChat && docker compose up -d) then open http://localhost:${LIBRECHAT_PORT:-3080}"

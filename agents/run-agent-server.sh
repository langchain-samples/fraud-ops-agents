#!/usr/bin/env bash
# Starts one Agent Server deployment per UI. Each traces to its own LangSmith Agent.
#
#   ./run-agent-server.sh copilotkit   # chat graphs with analyst sign-off, 127.0.0.1:2024 (deployments/copilotkit)
#   ./run-agent-server.sh librechat    # read-only typed tool graphs for MCP, 0.0.0.0:2025 (deployments/librechat)
#
# Settings come from ../.env; anything already exported in your shell wins.
# Model: ANTHROPIC_API_KEY, plus ANTHROPIC_BASE_URL to route through a gateway.
#
# Local demo only: `langgraph dev` has no authentication. The LibreChat deployment
# listens on all interfaces so LibreChat's Docker container can reach it; keep this
# machine off untrusted networks, or add Agent Server auth before sharing it.
set -euo pipefail
cd "$(dirname "$0")"
ui="${1:?usage: $0 copilotkit|librechat}"
case "$ui" in
  copilotkit) port=2024; host=127.0.0.1 ;;
  librechat)  port=2025; host=0.0.0.0 ;;
  *) echo "unknown UI: $ui" >&2; exit 1 ;;
esac

# Load ../.env without overriding variables already set in the shell.
while IFS='=' read -r key value; do
  [[ "$key" =~ ^[A-Z_][A-Z0-9_]*$ ]] || continue
  [ -n "${!key:-}" ] && continue
  value="${value%\"}"; value="${value#\"}"
  export "$key=$value"
done < <(grep -E '^[A-Z_][A-Z0-9_]*=' ../.env)
project_dir="$(pwd)"

# Address traces to the LangSmith Agent for this UI rather than to a project name.
unset LANGSMITH_PROJECT
export LANGSMITH_AGENT_ID="fraud-ops-$ui"
export LANGSMITH_AGENT_ENVIRONMENT="${LANGSMITH_AGENT_ENVIRONMENT:-local}"

echo "Tracing to LangSmith Agent $LANGSMITH_AGENT_ID ($LANGSMITH_AGENT_ENVIRONMENT) on $host:$port"
echo "Model endpoint: ${ANTHROPIC_BASE_URL:-https://api.anthropic.com}"
# Each deployment runs from its own folder, so their local state (.langgraph_api) stays separate.
cd "deployments/$ui"
exec uv run --project "$project_dir" langgraph dev --host "$host" --port "$port" --no-browser

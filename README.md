# Fraud-ops agents behind CopilotKit and LibreChat, traced in LangSmith

A reference build for card-not-present fraud operations: three agents on LangSmith Agent Server,
served to two chat front ends, with tracing, online evaluators, offline experiments and a CI gate
in LangSmith. All data is synthetic, generated from a fixed seed.

- **CopilotKit** (an embedded chat widget) talks to the agents through CopilotKit's built-in
  LangGraph connector, including human-in-the-loop sign-off.
- **LibreChat** (a self-hosted chat app) calls read-only versions of the agents as MCP tools.

> **Local demo only.** `langgraph dev` has no authentication, the LibreChat deployment listens on
> all interfaces so LibreChat's Docker container can reach it, the CopilotKit feedback endpoint
> has no user auth, and the LibreChat setup enables open registration. Add
> [Agent Server auth](https://docs.langchain.com/langsmith/auth) and your app's login before
> running this anywhere shared.

```
 CopilotKit app (Next.js, :3000)                 LibreChat (Docker, :3080)
   LangGraphAgent connector                        MCP client (streamable-http)
            |                                                |
            v                                                v
 Agent Server: deployments/copilotkit             Agent Server: deployments/librechat
   127.0.0.1:2024                                   0.0.0.0:2025
   rules_builder                                    rules_builder_tool
   transaction_review (analyst sign-off)            transaction_review_tool   (read-only)
   review_queue_triage
            |                                                |
            v                                                v
 LangSmith Agent fraud-ops-copilotkit             LangSmith Agent fraud-ops-librechat

Both deployments run the same package (agents/src/fraud_ops): same prompts, tools and data.
```

| Use case | Agent | Front end | LangSmith pieces |
| --- | --- | --- | --- |
| Rules builder: plain-language idea to a validated, backtested rule | `rules_builder` (chat), `rules_builder_tool` (typed) | CopilotKit, LibreChat | Dataset and 6 code evaluators with a CI gate; online checks on rule validity |
| Transaction review: evidence, recommendation, analyst sign-off | `transaction_review` (human-in-the-loop on `record_decision`), `transaction_review_tool` (read-only) | CopilotKit (approval card), LibreChat (read-only) | Dataset with ground-truth labels; online checks on audit completeness and cited evidence |
| Review queue triage: auto-close easy orders, escalate hard ones | `review_queue_triage` (Deep Agent with a reviewer subagent; sign-off on declines only) | CopilotKit | Trace tree of parallel subagent reviews |

## How the agents work

`agents/src/fraud_ops` is four layers; only the last one calls a model.

- `data.py`: synthetic orders, customer history, identity-vendor and device signals.
- `rules.py`: a small rules engine that validates a rule against the field catalogue and backtests it
  on 500 labelled orders. The model proposes rules; code decides whether they're valid and how good they are.
- `tools.py`: those functions as tools. `record_decision` is the only write.
- `agents.py`: the agents. Each is a system prompt plus a tool set on LangChain's agent loop. Transaction
  review pauses `record_decision` for analyst sign-off. Queue triage is a Deep Agent that fans out to a
  reviewer subagent and pauses only declines. The `*_tool` graphs wrap the same prompts and tools with
  typed input and output for MCP clients.

## Run it

Prereqs: Docker, Node 20+, [uv](https://docs.astral.sh/uv/), the [LangSmith CLI](https://docs.langchain.com/langsmith/cli).

1. `cp .env.example .env` and fill in `ANTHROPIC_API_KEY`, `LANGSMITH_API_KEY` and, if the key reaches
   several workspaces, `LANGSMITH_WORKSPACE_ID`. To use a gateway, also set `ANTHROPIC_BASE_URL`.
2. Create the two LangSmith Agents and attach the online evaluators (once per workspace):

   ```bash
   langsmith agents create --id fraud-ops-copilotkit --name "Fraud ops (CopilotKit UI)" --source-type EXTERNAL
   langsmith agents create --id fraud-ops-librechat  --name "Fraud ops (LibreChat UI)"  --source-type EXTERNAL
   up() { langsmith evaluators upload evals/online_evaluators.py --function "$1" --name "$1" \
            --project "$2" --trace-filter "and(eq(name, \"$3\"), eq(is_root, true))"; }
   up rule_in_answer_is_valid    fraud-ops-copilotkit-local rules_builder
   up decision_audit_complete    fraud-ops-copilotkit-local transaction_review
   up rule_tool_backtest_ok      fraud-ops-librechat-local  rules_builder_tool
   up review_tool_cites_evidence fraud-ops-librechat-local  transaction_review_tool
   ```

3. Agents, one deployment per UI: `cd agents && uv sync`, then `./run-agent-server.sh copilotkit`
   (port 2024) and, in another terminal, `./run-agent-server.sh librechat` (port 2025). Each traces to
   its own LangSmith Agent, environment `local` (override with `LANGSMITH_AGENT_ENVIRONMENT`).
4. CopilotKit: `cd copilotkit-app && npm install`, link the env file with `ln -s ../.env .env.local`,
   then `npm run dev` and open http://localhost:3000.
5. LibreChat: `./librechat/setup.sh`, then `cd librechat/LibreChat && docker compose up -d`.
   Open http://localhost:3080, register, pick an Anthropic model, and enable the `fraud-ops`
   MCP server in the chat's tools menu.
6. Smoke tests: `cd agents && uv run python scripts/smoke.py tools` (LibreChat deployment), and
   `uv run python scripts/smoke.py signoff|rules_chat` or `uv run python scripts/triage.py`
   (CopilotKit deployment).
7. Evals: `uv run --project agents python evals/run_evals.py rules --gate 0.75` and
   `... review --gate 0.8`. `.github/workflows/agent-evals.yml` runs both on every pull request.

## Layout

- `agents/`: the `fraud_ops` package, `deployments/<ui>/langgraph.json` (one Agent Server config per UI),
  `run-agent-server.sh`, and smoke-test scripts.
- `copilotkit-app/`: Next.js app. `app/api/copilotkit/[[...slug]]/route.ts` is the whole integration
  (one `LangGraphAgent` per graph). `app/api/feedback` sends thumbs up/down to LangSmith as thread feedback.
- `librechat/`: `librechat.yaml` (MCP server and SSRF allowlist), a compose override, and `setup.sh`.
- `evals/`: datasets, offline evaluators and the CI gate runner, plus online evaluators.

## Notes

- Don't enable `LANGSMITH_TRACING` inside LibreChat: it breaks LibreChat's own chat runs. The agents
  trace from Agent Server, so their traces are complete either way.
- LibreChat blocks private MCP targets by default, so `librechat.yaml` allowlists exactly
  `host.docker.internal:2025`.
- `langsmith evaluators upload` sends only the named function, so each online evaluator keeps its
  imports and helpers inside its own body.

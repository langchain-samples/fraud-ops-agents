# Fraud-ops agents behind CopilotKit and LibreChat, traced in LangSmith

A reference build for card-not-present fraud operations: three agents on LangSmith Agent Server,
served to two chat front ends, with tracing, online evaluators, offline experiments and a CI gate
in LangSmith. All data is synthetic, generated from a fixed seed.

- **CopilotKit** (an embedded chat widget) talks to the agents through CopilotKit's built-in
  LangGraph connector, including human-in-the-loop sign-off.
- **LibreChat** (a self-hosted chat app) stays the place people build and run agents. Its agents call
  ours as MCP tools, analyst sign-off uses LibreChat's own approval card, and LibreChat's own agent
  traces and ratings reach LangSmith through two small sidecars, with no change to LibreChat itself.

> **Local demo only.** `langgraph dev` has no authentication beyond recording the LibreChat user,
> the LibreChat deployment listens on all interfaces so LibreChat's Docker container can reach it,
> the CopilotKit feedback endpoint has no user auth, and the LibreChat setup enables open registration. Add
> [Agent Server auth](https://docs.langchain.com/langsmith/auth) and your app's login before
> running this anywhere shared.

```
 CopilotKit app (Next.js, :3000)            LibreChat (Docker, :3080): its own agents and chats
   LangGraphAgent connector                   MCP client --------------------+   "Langfuse" export
            |                                 approval card on writes        |   (traces + ratings)
            v                                                                v           |
 Agent Server: deployments/copilotkit       Agent Server: deployments/librechat          v
   127.0.0.1:2024                             0.0.0.0:2025, records LibreChat user  langsmith-bridge
   rules_builder                              rules_builder_tool                       |  ratings -> feedback
   transaction_review (sign-off)              transaction_review_tool                  v
   review_queue_triage                        record_decision_tool (write)         otel-collector
            |                                                |                     (Langfuse -> LangSmith
            v                                                v                      attribute renaming)
 LangSmith Agent fraud-ops-copilotkit       LangSmith Agent fraud-ops-librechat <---------+
                                              one thread per LibreChat conversation:
                                              LibreChat's turns + our tool runs + ratings

Both deployments run the same package (agents/src/fraud_ops): same prompts, tools and data.
```

| Use case | Agent | Front end | LangSmith pieces |
| --- | --- | --- | --- |
| Rules builder: plain-language idea to a validated, backtested rule | `rules_builder` (chat), `rules_builder_tool` (typed) | CopilotKit, LibreChat | Dataset and 6 code evaluators with a CI gate; online checks on rule validity |
| Transaction review: evidence, recommendation, analyst sign-off | `transaction_review` (human-in-the-loop on `record_decision`); `transaction_review_tool` and `record_decision_tool` for MCP | CopilotKit (interrupt card), LibreChat (LibreChat's own approval card on `record_decision_tool`) | Dataset with ground-truth labels; online checks on audit completeness, cited evidence and decision rationale |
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
   up decision_tool_has_rationale fraud-ops-librechat-local record_decision_tool
   ```

3. Agents, one deployment per UI: `cd agents && uv sync`, then `./run-agent-server.sh copilotkit`
   (port 2024) and, in another terminal, `./run-agent-server.sh librechat` (port 2025). Each traces to
   its own LangSmith Agent, environment `local` (override with `LANGSMITH_AGENT_ENVIRONMENT`).
4. CopilotKit: `cd copilotkit-app && npm install`, link the env file with `ln -s ../.env .env.local`,
   then `npm run dev` and open http://localhost:3000.
5. LibreChat: `./librechat/setup.sh`, then `cd librechat/LibreChat && docker compose up -d`. This
   also starts the `otel-collector` and `langsmith-bridge` sidecars. Open http://localhost:3080,
   register, pick an Anthropic model, and enable the `fraud-ops` MCP server in the chat's tools menu.
   Try: `Review txn_09016 with the fraud-ops review tool, then record your decision` to see the
   approval card, then rate the answer from the message's More options menu.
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
- `librechat/`: `librechat.yaml` (MCP server, identity headers, SSRF allowlist, approval rule), the
  compose override with two sidecars, `otel-collector.yaml` (Langfuse-to-LangSmith attribute
  renaming), `langsmith-bridge/bridge.py` (trace pass-through and ratings to feedback), and `setup.sh`.
- `evals/`: datasets, offline evaluators and the CI gate runner, plus online evaluators.

## How LibreChat connects (no LibreChat code changes)

| Need | How |
| --- | --- |
| LibreChat agents use ours | MCP server `fraud-ops` in `librechat.yaml`, limited to the three `*_tool` graphs |
| Analyst sign-off | `endpoints.agents.toolApproval.ask` on `record_decision_tool`: LibreChat's own approve, reject, edit or respond card |
| LibreChat's own agent traces in LangSmith | LibreChat exports Langfuse-format OTLP to `LANGFUSE_BASE_URL` = the bridge, which forwards to the collector; the collector renames attributes and exports to LangSmith |
| One thread per conversation | LibreChat sends the conversation ID in a `session_id` header; `configurable_headers` copies it into our run's metadata; the collector sets the same ID on LibreChat's spans |
| Who asked | `X-LibreChat-User-*` headers; Agent Server auth records the user as the run identity |
| Ratings | LibreChat posts Langfuse scores to the bridge, which writes LangSmith feedback on the rated run (or the thread) |

## Notes

- Don't enable `LANGSMITH_TRACING` inside LibreChat: it breaks LibreChat's own chat runs. Use the
  collector path above.
- LibreChat redacts MCP tool outputs in its own spans. Our tool runs are traced in full by Agent Server
  in the same thread.
- LibreChat's startup check of MCP servers sends none of the configured headers, so a header-based
  secret makes LibreChat treat the server as needing OAuth. Restrict access by network policy, or validate
  LibreChat's per-user OIDC token in `librechat_auth.py`.
- LibreChat blocks private MCP targets by default, so `librechat.yaml` allowlists exactly
  `host.docker.internal:2025`.
- `langsmith evaluators upload` sends only the named function, so each online evaluator keeps its
  imports and helpers inside its own body.

// CopilotKit runtime: relays the chat UI to agents running on Agent Server.
// The agents themselves (and their LangSmith tracing) live in ../agents.
import { CopilotRuntime, createCopilotRuntimeHandler } from "@copilotkit/runtime/v2";
import { LangGraphAgent } from "@copilotkit/runtime/langgraph";

const deploymentUrl = process.env.LANGGRAPH_DEPLOYMENT_URL || "http://localhost:2024";
const langsmithApiKey = process.env.LANGSMITH_API_KEY || "";

const agent = (graphId: string) => new LangGraphAgent({ deploymentUrl, graphId, langsmithApiKey });

const runtime = new CopilotRuntime({
  agents: {
    rules_builder: agent("rules_builder"),
    transaction_review: agent("transaction_review"),
    review_queue_triage: agent("review_queue_triage"),
  },
});

const handler = createCopilotRuntimeHandler({ runtime, basePath: "/api/copilotkit" });
export const GET = handler;
export const POST = handler;
export const PATCH = handler;
export const DELETE = handler;

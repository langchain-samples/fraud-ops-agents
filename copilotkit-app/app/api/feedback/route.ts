// Turns CopilotKit thumbs up/down into LangSmith feedback on the conversation thread.
// CopilotKit's threadId becomes the LangGraph thread_id on Agent Server, which
// LangSmith uses to group that conversation's traces into a thread.
//
// Feedback is addressed to the CopilotKit deployment's LangSmith Agent and environment
// (lrn:agents/<id>/environments/<env>), the same place its traces go.

const endpoint = (process.env.LANGSMITH_ENDPOINT || "https://api.smith.langchain.com").replace(/\/$/, "");
const agentId = process.env.COPILOTKIT_LANGSMITH_AGENT_ID || "fraud-ops-copilotkit";
const environment = process.env.COPILOTKIT_LANGSMITH_AGENT_ENVIRONMENT || "local";

export async function POST(req: Request) {
  // Only accept ratings from this app's own pages. The endpoint has no user auth, so
  // put it behind your app's login before exposing it beyond a local demo.
  const origin = req.headers.get("origin");
  if (origin && new URL(origin).host !== req.headers.get("host")) {
    return Response.json({ ok: false, error: "cross-origin request" }, { status: 403 });
  }

  const apiKey = process.env.LANGSMITH_API_KEY;
  if (!apiKey) return Response.json({ ok: false, error: "LANGSMITH_API_KEY not set" }, { status: 500 });

  const { threadId, agentId: copilotAgent, score, messageText } = await req.json();

  // POST /api/v1/feedback with feedback_thread_id = thread-level feedback.
  const res = await fetch(`${endpoint}/api/v1/feedback`, {
    method: "POST",
    headers: {
      "x-api-key": apiKey,
      "content-type": "application/json",
      // Keys that reach several workspaces must name one.
      ...(process.env.LANGSMITH_WORKSPACE_ID ? { "x-tenant-id": process.env.LANGSMITH_WORKSPACE_ID } : {}),
    },
    body: JSON.stringify({
      key: "user_thumbs",
      score,
      comment: messageText ? `Rated reply: ${String(messageText).slice(0, 500)}` : undefined,
      address: `lrn:agents/${agentId}/environments/${environment}`,
      feedback_thread_id: threadId,
      feedback_source: { type: "app", metadata: { copilotAgent, threadId } },
    }),
  });
  return Response.json({ ok: res.ok, status: res.status, detail: res.ok ? undefined : await res.text() });
}

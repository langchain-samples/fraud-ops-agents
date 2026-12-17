"use client";
import { useMemo, useState } from "react";
import { CopilotChat, useInterrupt } from "@copilotkit/react-core/v2";

type AgentKey = "rules_builder" | "transaction_review" | "review_queue_triage";

const AGENTS: Record<AgentKey, { label: string; help: React.ReactNode }> = {
  rules_builder: {
    label: "Rules builder",
    help: (
      <>
        <h2>Rules builder</h2>
        <p>Describe a rule in plain language. The agent checks the field catalogue, drafts the rule, validates it and backtests it on 500 labelled transactions.</p>
        <p>Try: <code>Flag orders over $800 from brand-new emails coming through a proxy</code></p>
        <p>Or: <code>The high_velocity_card rule has too many false positives. Propose a tighter version.</code></p>
      </>
    ),
  },
  transaction_review: {
    label: "Transaction review",
    help: (
      <>
        <h2>Transaction review helper</h2>
        <p>Give it a transaction id. It gathers order, history, device and identity-vendor signals, then recommends a decision with evidence.</p>
        <p>Ask it to record the decision and you get an <b>analyst sign-off card</b>: approve, edit or reject before anything is written.</p>
        <p>Try: <code>Review txn_09002, then record your decision</code> (ids txn_09001 to txn_09020)</p>
      </>
    ),
  },
  review_queue_triage: {
    label: "Queue triage",
    help: (
      <>
        <h2>Review queue triage</h2>
        <p>A deep agent works the whole manual review queue, delegating each order to a reviewer subagent in parallel.</p>
        <p>Clear low-risk orders are approved automatically, declines wait for analyst sign-off, the rest are escalated.</p>
        <p>Try: <code>Triage the review queue</code></p>
      </>
    ),
  },
};

// HumanInTheLoopMiddleware interrupts carry {action_requests, review_configs}.
// Depending on the transport the payload arrives in event.value, interrupt.value
// or interrupt.metadata, sometimes as a JSON string.
function extractRequests(props: any): any[] {
  const candidates = [props?.event?.value, props?.interrupt?.value, props?.interrupt?.metadata, props?.interrupt];
  for (let c of candidates) {
    if (typeof c === "string") {
      try { c = JSON.parse(c); } catch { continue; }
    }
    if (Array.isArray(c)) c = c[0]?.value ?? c[0];
    if (c?.action_requests) return c.action_requests;
  }
  return [];
}

function ApprovalCard(props: any) {
  const requests = extractRequests(props);
  const [reason, setReason] = useState("");
  const [done, setDone] = useState<string | null>(null);
  if (done) return <div className="approval">Analyst decision sent: {done}</div>;
  const decide = (type: "approve" | "reject") => {
    setDone(type);
    const decisions = (requests.length ? requests : [null]).map(() =>
      type === "approve" ? { type: "approve" } : { type: "reject", message: reason || "Rejected by analyst" },
    );
    props.resolve({ decisions });
  };
  return (
    <div className="approval">
      <b>Analyst sign-off needed</b>
      {requests.length ? (
        requests.map((r: any, i: number) => (
          <pre key={i}>{r.name}({JSON.stringify(r.args, null, 2)})</pre>
        ))
      ) : (
        <pre>{JSON.stringify(props.event?.value ?? props.interrupt, null, 2)}</pre>
      )}
      <input placeholder="Reason (required to reject)" value={reason} onChange={(e) => setReason(e.target.value)} />
      <button className="approve" onClick={() => decide("approve")}>Approve</button>
      <button className="reject" disabled={!reason} onClick={() => decide("reject")}>Reject</button>
    </div>
  );
}

function AgentChat({ agentId }: { agentId: AgentKey }) {
  const threadId = useMemo(() => crypto.randomUUID(), [agentId]);

  useInterrupt({ agentId, render: (props) => <ApprovalCard {...props} /> });

  const sendFeedback = (score: number) => (message: any) =>
    fetch("/api/feedback", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ threadId, agentId, score, messageText: typeof message?.content === "string" ? message.content : "" }),
    });

  return (
    <CopilotChat
      className="chat"
      agentId={agentId}
      threadId={threadId}
      messageView={{ assistantMessage: { onThumbsUp: sendFeedback(1), onThumbsDown: sendFeedback(0) } }}
    />
  );
}

export default function Page() {
  const [agent, setAgent] = useState<AgentKey>("transaction_review");
  return (
    <>
      <header>
        <h1>Fraud ops copilot</h1>
        <nav>
          {(Object.keys(AGENTS) as AgentKey[]).map((k) => (
            <button key={k} className={k === agent ? "active" : ""} onClick={() => setAgent(k)}>
              {AGENTS[k].label}
            </button>
          ))}
        </nav>
      </header>
      <main>
        <aside>{AGENTS[agent].help}</aside>
        <AgentChat key={agent} agentId={agent} />
      </main>
    </>
  );
}

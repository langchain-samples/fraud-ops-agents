"""End-to-end smoke test against a running Agent Server (what the front ends call)."""
import asyncio, json, os, sys
from langgraph_sdk import get_client

c = get_client(url=os.environ.get("AGENT_SERVER_URL", "http://localhost:2024"))

async def tool_graphs():
    # LibreChat deployment (default port 2025 when AGENT_SERVER_URL is unset)
    global c
    c = get_client(url=os.environ.get("AGENT_SERVER_URL", "http://localhost:2025"))
    t = await c.threads.create()
    r = await c.runs.wait(t["thread_id"], "rules_builder_tool", input={"request": "Flag orders over $800 from brand-new emails coming through a proxy."})
    print("RULES_TOOL", json.dumps({"rule": r.get("rule"), "backtest": r.get("backtest")})[:900])
    t = await c.threads.create()
    r = await c.runs.wait(t["thread_id"], "transaction_review_tool", input={"transaction_id": "txn_09002"})
    print("REVIEW_TOOL", json.dumps(r)[:700])

async def signoff():
    t = await c.threads.create()
    tid = t["thread_id"]
    await c.runs.wait(tid, "transaction_review", input={"messages": [{"role": "user", "content": "Review txn_09002, then record your decision."}]})
    state = await c.threads.get_state(tid)
    ints = [i for task in state.get("tasks", []) for i in task.get("interrupts", [])] or state.get("interrupts", [])
    print("INTERRUPT_COUNT", len(ints))
    if ints:
        print("INTERRUPT_VALUE", json.dumps(ints[0].get("value"))[:800])
        await c.runs.wait(tid, "transaction_review", command={"resume": {"decisions": [{"type": "approve"}]}})
        state = await c.threads.get_state(tid)
        msgs = state["values"]["messages"]
        tool_msgs = [m for m in msgs if m.get("type") == "tool" and m.get("name") == "record_decision"]
        print("RECORDED", tool_msgs[-1]["content"][:300] if tool_msgs else "none")
        last = msgs[-1]["content"]
        print("FINAL", (last if isinstance(last, str) else json.dumps(last))[:400])
    print("THREAD", tid)

async def rules_chat():
    t = await c.threads.create()
    await c.runs.wait(t["thread_id"], "rules_builder", input={"messages": [{"role": "user", "content": "Review first orders from accounts less than a week old when billing and shipping addresses differ."}]})
    st = await c.threads.get_state(t["thread_id"])
    last = st["values"]["messages"][-1]["content"]
    print("RULES_CHAT", (last if isinstance(last, str) else json.dumps(last))[:300])

asyncio.run({"tools": tool_graphs, "signoff": signoff, "rules_chat": rules_chat}[sys.argv[1]]())

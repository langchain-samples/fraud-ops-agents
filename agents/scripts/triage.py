"""Run queue triage end to end, approving every decline that pauses for sign-off."""
import asyncio, json, os, time
from langgraph_sdk import get_client

c = get_client(url=os.environ.get("AGENT_SERVER_URL", "http://localhost:2024"))

async def main():
    t0 = time.time()
    tid = (await c.threads.create())["thread_id"]
    kw = {"input": {"messages": [{"role": "user", "content": "Triage the review queue."}]}}
    pauses = 0
    for _ in range(10):
        await c.runs.wait(tid, "review_queue_triage", **kw)
        st = await c.threads.get_state(tid)
        ints = [i for task in st.get("tasks", []) for i in task.get("interrupts", [])]
        if not ints:
            break
        pauses += 1
        reqs = ints[0]["value"]["action_requests"]
        print(f"PAUSE {pauses}: {[ (r['args']['transaction_id'], r['args']['decision']) for r in reqs]}")
        kw = {"command": {"resume": {"decisions": [{"type": "approve"} for _ in reqs]}}}
    msgs = st["values"]["messages"]
    decisions = [json.loads(m["content"]) for m in msgs if m.get("type") == "tool" and m.get("name") == "record_decision" and m["content"].startswith("{")]
    print("DECISIONS", json.dumps([(d["transaction_id"], d["decision"]) for d in decisions]))
    last = msgs[-1]["content"]
    print("FINAL", (last if isinstance(last, str) else json.dumps(last))[:2500])
    print(f"THREAD {tid}  seconds={time.time()-t0:.0f}")

asyncio.run(main())

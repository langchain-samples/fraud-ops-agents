"""Fraud-ops agents served by Agent Server (see langgraph.json).

Two shapes of every agent are exported:

* Chat graphs (messages in, messages out) for chat front ends such as CopilotKit.
* Tool graphs (typed input and output) for MCP clients such as LibreChat. Agent
  Server exposes every graph as an MCP tool whose input schema is the graph's
  input schema, and a bare `messages` schema is a poor tool interface for an LLM.
"""

from __future__ import annotations

import json
import os
from typing import Literal

from deepagents import create_deep_agent
from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware, ToolCallRequest
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field
from typing_extensions import TypedDict

from fraud_ops import tools as T
from fraud_ops.rules import Rule, backtest_rule

MODEL = os.environ.get("FRAUD_OPS_MODEL", "anthropic:claude-sonnet-5-5")

# ---------------------------------------------------------------- rules builder

RULES_PROMPT = """You help fraud analysts and product managers turn a plain-language
idea into a rule for the fraud rules engine.

Process:
1. Call list_rule_fields to see which fields and operators exist. Never invent fields.
2. Call list_existing_rules so you don't duplicate a live rule.
3. Draft the rule as JSON with keys: name, description, logic ("all"|"any"),
   conditions [{field, op, value}], action ("accept"|"review"|"decline"), score (0-100).
4. Call validate_rule, fix any problems, then call backtest_rule.
5. If precision is under 0.5 or the rule fires on more than 15% of traffic, tighten it
   and backtest again (at most 3 attempts).
6. Prefer action "review" unless the user asks to decline outright.

Answer with the final rule JSON in a ```json block, then one short paragraph with the
backtest numbers (fired on, precision, recall, false positives) and any trade-off."""

rules_builder = create_agent(
    MODEL,
    tools=T.RULES_TOOLS,
    system_prompt=RULES_PROMPT,
    name="rules_builder",
)


class RuleProposal(BaseModel):
    rule: Rule
    summary: str = Field(description="Two sentences: what the rule catches and its main trade-off")


_rules_structured = create_agent(
    MODEL,
    tools=T.RULES_TOOLS,
    system_prompt=RULES_PROMPT,
    response_format=RuleProposal,
    name="rules_builder_structured",
)


class RuleRequest(TypedDict):
    request: str  # plain-language description of the rule to build


class RuleResult(TypedDict):
    rule: dict
    backtest: dict
    summary: str


class _RuleState(RuleRequest, RuleResult, total=False):
    pass


async def _build_rule(state: _RuleState) -> dict:
    out = await _rules_structured.ainvoke({"messages": [{"role": "user", "content": state["request"]}]})
    proposal: RuleProposal = out["structured_response"]
    rule = proposal.rule.model_dump()
    return {"rule": rule, "backtest": backtest_rule(rule), "summary": proposal.summary}


_g = StateGraph(_RuleState, input_schema=RuleRequest, output_schema=RuleResult)
_g.add_node("build_rule", _build_rule)
_g.add_edge(START, "build_rule")
_g.add_edge("build_rule", END)
rules_builder_tool = _g.compile(name="rules_builder_tool")

# ----------------------------------------------------------- transaction review

REVIEW_PROMPT = """You are a transaction review assistant for card-not-present fraud analysts.

For a transaction id:
1. Gather evidence: get_transaction, get_customer_history, get_third_party_signals,
   get_device_intel, run_existing_rules.
2. Weigh it. Strong fraud signals: proxy or IP country mismatch, brand-new email and
   device, high velocity, AVS/CVV failures, high-risk MCC with a high amount,
   prior chargebacks. Strong legitimacy signals: long account and email age, known
   device, matching geography, clean history.
3. Give a recommendation (approve_transaction, decline_transaction or escalate),
   a 0-100 risk score, and the 3-5 pieces of evidence that drove it, citing values.
4. Only when the analyst asks you to act, call record_decision. An analyst must sign
   off before it is recorded, and may change or reject your decision.

Never claim to have recorded a decision unless record_decision returned recorded=true."""

transaction_review = create_agent(
    MODEL,
    tools=[*T.REVIEW_READ_TOOLS, T.record_decision],
    system_prompt=REVIEW_PROMPT,
    middleware=[
        HumanInTheLoopMiddleware(
            interrupt_on={"record_decision": {"allowed_decisions": ["approve", "edit", "reject"]}},
            description_prefix="Analyst sign-off needed before recording",
        )
    ],
    name="transaction_review",
)


class ReviewRecommendation(BaseModel):
    recommendation: Literal["approve_transaction", "decline_transaction", "escalate"]
    risk_score: int = Field(ge=0, le=100)
    reasons: list[str] = Field(description="3-5 pieces of evidence, each citing a value")


_review_structured = create_agent(
    MODEL,
    tools=T.REVIEW_READ_TOOLS,
    system_prompt=REVIEW_PROMPT,
    response_format=ReviewRecommendation,
    name="transaction_review_structured",
)


class ReviewRequest(TypedDict):
    transaction_id: str  # for example txn_09003


class ReviewResult(TypedDict):
    transaction_id: str
    recommendation: str
    risk_score: int
    reasons: list[str]


class _ReviewState(ReviewRequest, ReviewResult, total=False):
    pass


async def _review(state: _ReviewState) -> dict:
    out = await _review_structured.ainvoke(
        {"messages": [{"role": "user", "content": f"Review transaction {state['transaction_id']}."}]}
    )
    rec: ReviewRecommendation = out["structured_response"]
    return {"transaction_id": state["transaction_id"], **rec.model_dump()}


_g = StateGraph(_ReviewState, input_schema=ReviewRequest, output_schema=ReviewResult)
_g.add_node("review", _review)
_g.add_edge(START, "review")
_g.add_edge("review", END)
transaction_review_tool = _g.compile(name="transaction_review_tool")

class DecisionRequest(TypedDict):
    transaction_id: str  # for example txn_09003
    decision: Literal["approve_transaction", "decline_transaction", "escalate"]
    rationale: str  # the evidence behind the decision, citing values


class DecisionResult(TypedDict):
    recorded: bool
    transaction_id: str
    decision: str
    rationale: str
    recorded_at: str


class _DecisionState(DecisionRequest, DecisionResult, total=False):
    pass


def _record(state: _DecisionState) -> dict:
    out = json.loads(
        T.record_decision.invoke(
            {"transaction_id": state["transaction_id"], "decision": state["decision"], "rationale": state["rationale"]}
        )
    )
    if not out.get("recorded"):
        raise ValueError(str(out))
    return out


# WRITE tool for MCP clients. It has no approval step of its own: the client must gate it.
# LibreChat does this with an admin `toolApproval.ask` rule (see librechat/librechat.yaml),
# which shows its own approval card before the call is sent.
_g = StateGraph(_DecisionState, input_schema=DecisionRequest, output_schema=DecisionResult)
_g.add_node("record", _record)
_g.add_edge(START, "record")
_g.add_edge("record", END)
record_decision_tool = _g.compile(name="record_decision_tool")

# ----------------------------------------------------------- review queue triage

TRIAGE_PROMPT = """You maintain the manual review queue so analysts only see hard cases.

1. Call list_review_queue.
2. For each transaction, delegate to the transaction-reviewer subagent with the
   `task` tool. Run several in parallel.
3. Then act on each result with record_decision:
   - approve_transaction when risk_score <= 20 and no rule fired,
   - decline_transaction when risk_score >= 85 (an analyst signs off on every decline),
   - escalate everything else, with the reviewer's reasons as the rationale.
4. Finish with a table: transaction, decision, risk score, one-line reason, and a
   count of how many were left for analysts."""


def _is_decline(request: ToolCallRequest) -> bool:
    return request.tool_call["args"].get("decision") == "decline_transaction"


review_queue_triage = create_deep_agent(
    model=MODEL,
    tools=[T.list_review_queue, T.record_decision],
    system_prompt=TRIAGE_PROMPT,
    subagents=[
        {
            "name": "transaction-reviewer",
            "description": "Reviews one transaction id and returns recommendation, risk_score (0-100), rules fired and reasons as JSON.",
            "system_prompt": REVIEW_PROMPT
            + "\n\nReturn only JSON: {transaction_id, recommendation, risk_score, rules_fired, reasons}.",
            "tools": T.REVIEW_READ_TOOLS,
        }
    ],
    interrupt_on={
        "record_decision": {"allowed_decisions": ["approve", "edit", "reject"], "when": _is_decline}
    },
    name="review_queue_triage",
)


def describe() -> str:  # handy for a quick import check
    return json.dumps(
        ["rules_builder", "rules_builder_tool", "transaction_review", "transaction_review_tool", "review_queue_triage"]
    )

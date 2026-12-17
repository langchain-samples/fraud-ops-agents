"""Tools shared by the fraud-ops agents. Read-only unless the name says otherwise."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from langchain.tools import tool

from fraud_ops import data
from fraud_ops.rules import backtest_rule as _backtest
from fraud_ops.rules import rule_fires
from fraud_ops.rules import validate_rule as _validate

# In-memory decision log. In production this is the case-management system;
# the LangSmith trace of each run is the agent-side audit record.
DECISION_LOG: list[dict] = []


# ---------- rules builder ----------


@tool
def list_rule_fields() -> str:
    """List every field a rule may reference, with its type and allowed operators."""
    return json.dumps(
        {
            name: {**spec, "operators": data.OPERATORS[spec["type"]]}
            for name, spec in data.RULE_FIELDS.items()
        },
        indent=1,
    )


@tool
def list_existing_rules() -> str:
    """List the rules already live in the rules engine, to avoid duplicates."""
    return json.dumps(data.EXISTING_RULES, indent=1)


@tool
def validate_rule(rule_json: str) -> str:
    """Check a rule (as a JSON string) against the schema and field catalogue.

    Returns "valid" or a list of problems to fix.
    """
    try:
        rule = json.loads(rule_json)
    except json.JSONDecodeError as exc:
        return f"not valid JSON: {exc}"
    errors = _validate(rule)
    return "valid" if not errors else json.dumps(errors)


@tool
def backtest_rule(rule_json: str) -> str:
    """Backtest a rule (as a JSON string) on 500 labelled historical transactions.

    Returns how often it fires, precision, recall and false positives.
    """
    try:
        rule = json.loads(rule_json)
    except json.JSONDecodeError as exc:
        return f"not valid JSON: {exc}"
    return json.dumps(_backtest(rule))


RULES_TOOLS = [list_rule_fields, list_existing_rules, validate_rule, backtest_rule]


# ---------- transaction review ----------


@tool
def get_transaction(transaction_id: str) -> str:
    """Fetch a transaction's details by id (for example txn_09003)."""
    t = data.get_txn(transaction_id)
    return json.dumps(data.public_view(t)) if t else f"no transaction {transaction_id}"


@tool
def get_customer_history(customer_id: str) -> str:
    """Summarise a customer's settled order history and confirmed fraud."""
    return json.dumps(data.customer_history(customer_id))


@tool
def get_third_party_signals(transaction_id: str) -> str:
    """Get identity-intelligence signals (email age, phone type, IP reputation) for a transaction."""
    t = data.get_txn(transaction_id)
    return json.dumps(data.third_party_signals(t)) if t else f"no transaction {transaction_id}"


@tool
def get_device_intel(transaction_id: str) -> str:
    """Get device intelligence for the device used in a transaction."""
    t = data.get_txn(transaction_id)
    return json.dumps(data.device_intel(t)) if t else f"no transaction {transaction_id}"


@tool
def run_existing_rules(transaction_id: str) -> str:
    """Run the live rules-engine rules against a transaction and list which fire."""
    t = data.get_txn(transaction_id)
    if not t:
        return f"no transaction {transaction_id}"
    fired = [r["name"] for r in data.EXISTING_RULES if rule_fires(r, t)]
    return json.dumps({"rules_fired": fired, "total_score": sum(r["score"] for r in data.EXISTING_RULES if r["name"] in fired)})


@tool
def list_review_queue() -> str:
    """List transaction ids waiting in the manual review queue, with amount and MCC."""
    return json.dumps(
        [
            {"transaction_id": t.transaction_id, "amount_usd": t.amount_usd, "mcc": t.mcc}
            for t in data.REVIEW_QUEUE
            if t.status == "pending_review"
        ]
    )


@tool
def record_decision(transaction_id: str, decision: str, rationale: str) -> str:
    """WRITE: record the final decision on a transaction in case management.

    decision must be one of: approve_transaction, decline_transaction, escalate.
    Requires analyst sign-off before it runs.
    """
    if decision not in {"approve_transaction", "decline_transaction", "escalate"}:
        return "decision must be approve_transaction, decline_transaction or escalate"
    entry = {
        "transaction_id": transaction_id,
        "decision": decision,
        "rationale": rationale,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    DECISION_LOG.append(entry)
    t = data.get_txn(transaction_id)
    if t and decision != "escalate":
        t.status = "decided"
    return json.dumps({"recorded": True, **entry})


REVIEW_READ_TOOLS = [
    get_transaction,
    get_customer_history,
    get_third_party_signals,
    get_device_intel,
    run_existing_rules,
]

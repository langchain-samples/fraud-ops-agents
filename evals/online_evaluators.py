"""Online code evaluators for production traces of the fraud-ops chat agents.

Uploaded to the tracing project with the LangSmith CLI (see README). Two constraints
of LangSmith's evaluator sandbox shape this file:

* `langsmith evaluators upload` sends only the named function, not the module, so
  each evaluator keeps its imports, helpers and constants inside its own body.
* Online evaluators receive only the run (no dataset example), so `example` is optional.
"""


def rule_in_answer_is_valid(run, example=None):
    """Rules builder: the final answer contains a rule that only uses real fields."""
    import json
    import re

    fields = {
        "amount_usd", "billing_country", "ip_country", "card_bin_country", "billing_shipping_mismatch",
        "mcc", "account_age_days", "email_age_days", "device_age_days", "is_new_device", "proxy_detected",
        "velocity_1h", "velocity_24h", "avs_result", "cvv_result", "prior_chargebacks",
    }

    def text(content):
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "".join(b.get("text", "") for b in content if isinstance(b, dict))
        return ""

    msgs = [m for m in ((run.get("outputs") or {}).get("messages") or []) if (m.get("type") or m.get("role")) in ("ai", "assistant")]
    if not msgs:
        return {}  # not applicable: no feedback row
    match = re.search(r"```json\s*(\{.*?\})\s*```", text(msgs[-1].get("content")), re.S)
    if not match:
        return {"key": "rule_in_answer_is_valid", "score": 0, "comment": "no ```json rule block in the final answer"}
    try:
        rule = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        return {"key": "rule_in_answer_is_valid", "score": 0, "comment": f"rule JSON does not parse: {exc}"}
    used = {c.get("field") for c in rule.get("conditions", [])}
    unknown = sorted(f for f in used if f not in fields)
    ok = bool(used) and not unknown and rule.get("action") in ("accept", "review", "decline")
    return {"key": "rule_in_answer_is_valid", "score": int(ok), "comment": f"fields={sorted(used)} unknown={unknown}"}


def decision_audit_complete(run, example=None):
    """Transaction review: every recorded decision carries a substantive rationale.

    Scores only traces where record_decision actually ran (after analyst sign-off).
    """
    import json

    def text(content):
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "".join(b.get("text", "") for b in content if isinstance(b, dict))
        return ""

    recorded = []
    for m in (run.get("outputs") or {}).get("messages") or []:
        if (m.get("type") or m.get("role")) == "tool" and m.get("name") == "record_decision":
            try:
                payload = json.loads(text(m.get("content")))
            except (json.JSONDecodeError, TypeError):
                continue
            if payload.get("recorded"):
                recorded.append(payload)
    if not recorded:
        return {}  # no recorded decision in this run: no feedback row
    thin = [r["transaction_id"] for r in recorded if len(r.get("rationale", "")) < 40]
    return {
        "key": "decision_audit_complete",
        "score": int(not thin),
        "comment": f"{len(recorded)} decision(s) recorded; thin rationale on {thin}" if thin else f"{len(recorded)} decision(s) recorded with rationale",
    }


# ---- LibreChat deployment: typed tool graphs return structured outputs ----


def rule_tool_backtest_ok(run, example=None):
    """rules_builder_tool: the returned rule validated and won't flood the queue (fires on <=15%)."""
    bt = (run.get("outputs") or {}).get("backtest") or {}
    if not bt:
        return {}
    if not bt.get("valid"):
        return {"key": "rule_tool_backtest_ok", "score": 0, "comment": f"invalid rule: {bt.get('errors')}"}
    ok = bt.get("fire_rate", 1) <= 0.15
    return {
        "key": "rule_tool_backtest_ok",
        "score": int(ok),
        "comment": f"fire_rate={bt.get('fire_rate')} precision={bt.get('precision')} recall={bt.get('recall')}",
    }


def review_tool_cites_evidence(run, example=None):
    """transaction_review_tool: at least three reasons, each citing a concrete value (audit requirement)."""
    out = run.get("outputs") or {}
    reasons = out.get("reasons")
    if reasons is None:
        return {}
    cited = [r for r in reasons if any(ch.isdigit() for ch in r) or "true" in r.lower() or "false" in r.lower()]
    return {
        "key": "review_tool_cites_evidence",
        "score": int(len(cited) >= 3),
        "comment": f"{out.get('recommendation')} risk={out.get('risk_score')}; {len(cited)} of {len(reasons)} reasons cite a value",
    }


def decision_tool_has_rationale(run, example=None):
    """record_decision_tool (LibreChat): each recorded decision carries a substantive rationale."""
    out = run.get("outputs") or {}
    if not out.get("recorded"):
        return {}
    rationale = out.get("rationale") or ""
    has_value = any(ch.isdigit() for ch in rationale)
    return {
        "key": "decision_tool_has_rationale",
        "score": int(len(rationale) >= 40 and has_value),
        "comment": f"{out.get('decision')} on {out.get('transaction_id')}; rationale {len(rationale)} chars, cites a value: {has_value}",
    }

"""A tiny rules engine: validate a rule against the field catalogue and backtest it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from fraud_ops.data import HISTORY, OPERATORS, RULE_FIELDS, Transaction


class Condition(BaseModel):
    field: str = Field(description="A field from the rule field catalogue")
    op: str = Field(description="Operator valid for the field's type")
    # Concrete types, not Any: structured output needs every schema node typed.
    value: bool | int | float | str | list[str] = Field(description="Comparison value; a list of strings for 'in' / 'not_in'")


class Rule(BaseModel):
    name: str = Field(description="snake_case rule name")
    description: str = Field(description="One sentence a fraud analyst would understand")
    logic: Literal["all", "any"] = Field(description="Whether all or any conditions must match")
    conditions: list[Condition]
    action: Literal["accept", "review", "decline"]
    score: int = Field(ge=0, le=100, description="Risk points the rule adds when it fires")


def validate_rule(rule: dict) -> list[str]:
    """Return a list of problems; empty means the rule is valid."""
    try:
        parsed = Rule.model_validate(rule)
    except Exception as exc:  # pydantic error text is already readable
        return [f"schema: {exc}"]
    errors = []
    if not parsed.conditions:
        errors.append("rule needs at least one condition")
    for i, c in enumerate(parsed.conditions):
        spec = RULE_FIELDS.get(c.field)
        if spec is None:
            errors.append(f"condition {i}: unknown field '{c.field}'")
            continue
        allowed = OPERATORS[spec["type"]]
        if c.op not in allowed:
            errors.append(f"condition {i}: operator '{c.op}' not allowed for {spec['type']} field '{c.field}' (use {allowed})")
        if spec["type"] == "number" and not isinstance(c.value, (int, float)):
            errors.append(f"condition {i}: '{c.field}' needs a number")
        if spec["type"] == "boolean" and not isinstance(c.value, bool):
            errors.append(f"condition {i}: '{c.field}' needs true or false")
        if c.op in ("in", "not_in") and not isinstance(c.value, list):
            errors.append(f"condition {i}: '{c.op}' needs a list value")
    return errors


def _matches(c: dict, t: Transaction) -> bool:
    v = getattr(t, c["field"])
    op, target = c["op"], c["value"]
    return {
        ">": lambda: v > target,
        ">=": lambda: v >= target,
        "<": lambda: v < target,
        "<=": lambda: v <= target,
        "==": lambda: v == target,
        "!=": lambda: v != target,
        "in": lambda: v in target,
        "not_in": lambda: v not in target,
    }[op]()


def rule_fires(rule: dict, t: Transaction) -> bool:
    results = [_matches(c, t) for c in rule["conditions"]]
    return all(results) if rule["logic"] == "all" else any(results)


def backtest_rule(rule: dict) -> dict:
    """Score a rule against 500 labelled historical transactions."""
    errors = validate_rule(rule)
    if errors:
        return {"valid": False, "errors": errors}
    hits = [t for t in HISTORY if rule_fires(rule, t)]
    fraud_total = sum(t.is_fraud for t in HISTORY)
    true_pos = sum(t.is_fraud for t in hits)
    return {
        "valid": True,
        "transactions_tested": len(HISTORY),
        "fired_on": len(hits),
        "fire_rate": round(len(hits) / len(HISTORY), 3),
        "fraud_caught": true_pos,
        "fraud_total": fraud_total,
        "precision": round(true_pos / len(hits), 3) if hits else 0.0,
        "recall": round(true_pos / fraud_total, 3) if fraud_total else 0.0,
        "false_positives": len(hits) - true_pos,
    }

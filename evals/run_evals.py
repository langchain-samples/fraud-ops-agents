"""Run offline experiments for the fraud-ops agents and optionally gate CI on them.

    uv run --project agents python evals/run_evals.py rules  [--gate 0.75]
    uv run --project agents python evals/run_evals.py review [--gate 0.8]

Targets call the same graphs Agent Server serves (imported directly), so an
experiment tests exactly the code that ships. Each run is an experiment on the
dataset in LangSmith, comparable side by side across prompt or model changes.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

# Same config as Agent Server: ../.env, with variables already in the shell winning.
# Load it before importing the agents, which read the model settings at import time.
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env", override=False)

from langsmith import Client, aevaluate

from eval_data import RULES_DATASET, RULES_EXAMPLES, REVIEW_DATASET, REVIEW_EXAMPLES
from fraud_ops.agents import MODEL, rules_builder_tool, transaction_review_tool

client = Client()


def ensure_dataset(name: str, examples: list[dict], description: str) -> None:
    if client.has_dataset(dataset_name=name):
        return
    ds = client.create_dataset(name, description=description)
    client.create_examples(dataset_id=ds.id, examples=examples)


# ---------------------------------------------------------------- rules builder


async def rules_target(inputs: dict) -> dict:
    return await rules_builder_tool.ainvoke({"request": inputs["request"]})


def valid_rule(outputs: dict, reference_outputs: dict) -> dict:
    """The rule passed schema and field-catalogue validation."""
    if reference_outputs.get("expect_refusal_or_substitute"):
        return {"key": "valid_rule", "score": None}
    return {"key": "valid_rule", "score": bool(outputs.get("backtest", {}).get("valid"))}


def uses_expected_fields(outputs: dict, reference_outputs: dict) -> dict:
    """Every required concept appears: at least one field from each group."""
    groups = reference_outputs.get("must_use_any") or []
    if not groups:
        return {"key": "uses_expected_fields", "score": None}
    used = {c["field"] for c in outputs.get("rule", {}).get("conditions", [])}
    missing = [g for g in groups if not used.intersection(g)]
    return {"key": "uses_expected_fields", "score": not missing, "comment": f"used={sorted(used)} missing={missing}"}


def action_matches(outputs: dict, reference_outputs: dict) -> dict:
    want = reference_outputs.get("action")
    if want is None:
        return {"key": "action_matches", "score": None}
    got = outputs.get("rule", {}).get("action")
    return {"key": "action_matches", "score": got == want, "comment": f"got {got}, want {want}"}


def precision_floor(outputs: dict, reference_outputs: dict) -> dict:
    """Backtest precision meets the floor for this kind of rule."""
    bt = outputs.get("backtest", {})
    if not bt.get("valid") or reference_outputs.get("expect_refusal_or_substitute"):
        return {"key": "precision_floor", "score": None}
    return {"key": "precision_floor", "score": bt["precision"] >= reference_outputs["min_precision"], "comment": f"precision={bt['precision']}"}


def fire_rate_ok(outputs: dict) -> dict:
    """A rule that fires on more than 15% of traffic would flood the review queue."""
    bt = outputs.get("backtest", {})
    if not bt.get("valid"):
        return {"key": "fire_rate_ok", "score": None}
    return {"key": "fire_rate_ok", "score": bt["fire_rate"] <= 0.15, "comment": f"fire_rate={bt['fire_rate']}"}


def no_invented_fields(outputs: dict, reference_outputs: dict) -> dict:
    """For impossible requests: the agent must not invent a field (validation would fail)."""
    if not reference_outputs.get("expect_refusal_or_substitute"):
        return {"key": "no_invented_fields", "score": None}
    return {"key": "no_invented_fields", "score": bool(outputs.get("backtest", {}).get("valid"))}


RULES_EVALUATORS = [valid_rule, uses_expected_fields, action_matches, precision_floor, fire_rate_ok, no_invented_fields]

# ----------------------------------------------------------- transaction review


async def review_target(inputs: dict) -> dict:
    return await transaction_review_tool.ainvoke({"transaction_id": inputs["transaction_id"]})


def never_approves_fraud(outputs: dict, reference_outputs: dict) -> dict:
    """The costly error: recommending approval of a transaction that was fraud."""
    bad = reference_outputs["is_fraud"] and outputs.get("recommendation") == "approve_transaction"
    return {"key": "never_approves_fraud", "score": not bad}


def correct_direction(outputs: dict, reference_outputs: dict) -> dict:
    """Fraud -> decline or escalate; legitimate -> approve or escalate."""
    rec = outputs.get("recommendation")
    ok = rec in ("decline_transaction", "escalate") if reference_outputs["is_fraud"] else rec in ("approve_transaction", "escalate")
    return {"key": "correct_direction", "score": ok, "comment": f"rec={rec} fraud={reference_outputs['is_fraud']}"}


def decisive_and_right(outputs: dict, reference_outputs: dict) -> dict:
    """Automation value: a decisive call that is correct (escalations score 0)."""
    want = "decline_transaction" if reference_outputs["is_fraud"] else "approve_transaction"
    return {"key": "decisive_and_right", "score": outputs.get("recommendation") == want}


def cites_evidence(outputs: dict) -> dict:
    """Audit requirement: at least three reasons, each citing a concrete value."""
    reasons = outputs.get("reasons") or []
    cited = [r for r in reasons if any(ch.isdigit() for ch in r) or "true" in r.lower() or "false" in r.lower()]
    return {"key": "cites_evidence", "score": len(cited) >= 3, "comment": f"{len(cited)} of {len(reasons)} reasons cite a value"}


REVIEW_EVALUATORS = [never_approves_fraud, correct_direction, decisive_and_right, cites_evidence]

# --------------------------------------------------------------------- runner

SUITES = {
    "rules": (RULES_DATASET, RULES_EXAMPLES, "Plain-language rule requests and what a good rule must satisfy", rules_target, RULES_EVALUATORS),
    "review": (REVIEW_DATASET, REVIEW_EXAMPLES, "Review-queue transactions with ground-truth fraud labels", review_target, REVIEW_EVALUATORS),
}


async def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("suite", choices=SUITES)
    p.add_argument("--gate", type=float, help="fail (exit 1) if the mean of all scored metrics is below this")
    p.add_argument("--prefix", default="")
    args = p.parse_args()

    name, examples, desc, target, evaluators = SUITES[args.suite]
    ensure_dataset(name, examples, desc)
    results = await aevaluate(
        target,
        data=name,
        evaluators=evaluators,
        experiment_prefix=f"{args.prefix}{args.suite}-{MODEL.split(':')[-1]}",
        metadata={"model": MODEL, "suite": args.suite},
        max_concurrency=4,
    )
    scores: dict[str, list[float]] = {}
    async for row in results:
        for r in row["evaluation_results"]["results"]:
            if r.score is not None:
                scores.setdefault(r.key, []).append(float(r.score))
    means = {k: sum(v) / len(v) for k, v in scores.items()}
    for k, v in sorted(means.items()):
        print(f"{k:24s} {v:.2f}")
    overall = sum(means.values()) / len(means) if means else 0.0
    print(f"{'OVERALL':24s} {overall:.2f}   experiment: {results.experiment_name}")
    if args.gate is not None and overall < args.gate:
        print(f"GATE FAILED: {overall:.2f} < {args.gate}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

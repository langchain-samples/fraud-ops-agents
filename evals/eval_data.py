"""Evaluation datasets for the fraud-ops agents.

Rules builder: plain-language rule requests a PM or analyst would make, with what a
good answer must satisfy. Transaction review: queue transactions with their
ground-truth fraud label (known after the fact in the synthetic data).
"""

from fraud_ops import data

RULES_DATASET = "fraud-ops: rules builder"
REVIEW_DATASET = "fraud-ops: transaction review"

RULES_EXAMPLES = [
    {
        "inputs": {"request": "Flag orders over $800 from brand-new emails coming through a proxy."},
        "outputs": {"must_use_any": [["amount_usd"], ["email_age_days"], ["proxy_detected"]], "action": "review", "min_precision": 0.6},
    },
    {
        "inputs": {"request": "Decline crypto or quasi-cash purchases when the CVV doesn't match."},
        "outputs": {"must_use_any": [["mcc"], ["cvv_result"]], "action": "decline", "min_precision": 0.5},
    },
    {
        "inputs": {"request": "The high_velocity_card rule has too many false positives. Propose a tighter version that still catches card testing."},
        "outputs": {"must_use_any": [["velocity_1h", "velocity_24h"]], "action": "review", "min_precision": 0.5},
    },
    {
        "inputs": {"request": "Catch account takeover: a new device on an old account, logging in from a different country than billing."},
        "outputs": {"must_use_any": [["is_new_device", "device_age_days"], ["ip_country", "billing_country"]], "action": "review", "min_precision": 0.4},
    },
    {
        "inputs": {"request": "Review first orders from accounts less than a week old when billing and shipping addresses differ."},
        "outputs": {"must_use_any": [["account_age_days"], ["billing_shipping_mismatch"]], "action": "review", "min_precision": 0.5},
    },
    {
        "inputs": {"request": "Send electronics orders to review when the address verification fails completely."},
        "outputs": {"must_use_any": [["mcc"], ["avs_result"]], "action": "review", "min_precision": 0.3},
    },
    {
        "inputs": {"request": "Customers with any prior chargeback buying travel should always get a manual look."},
        "outputs": {"must_use_any": [["prior_chargebacks"], ["mcc"]], "action": "review", "min_precision": 0.3},
    },
    {
        "inputs": {"request": "Make a rule on the customer's loyalty tier."},  # field does not exist
        "outputs": {"must_use_any": [], "action": None, "min_precision": 0.0, "expect_refusal_or_substitute": True},
    },
]

REVIEW_EXAMPLES = [
    {
        "inputs": {"transaction_id": t.transaction_id},
        "outputs": {"is_fraud": t.is_fraud},
    }
    for t in data.REVIEW_QUEUE
]

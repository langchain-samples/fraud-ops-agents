"""Synthetic card-not-present transaction data for the fraud-ops demo agents.

Everything here is generated deterministically from a fixed seed, so evals and
backtests give the same numbers on every run. No real customer data is used.
"""

from __future__ import annotations

import random
import zlib
from dataclasses import asdict, dataclass

SEED = 7

COUNTRIES = ["US", "US", "US", "US", "CA", "GB", "DE", "BR", "NG", "IN", "RO"]
HIGH_RISK_COUNTRIES = {"NG", "RO", "BR"}
MCCS = {
    "5732": "Electronics",
    "5812": "Restaurants",
    "5999": "Misc retail",
    "4722": "Travel agencies",
    "6051": "Crypto / quasi-cash",
    "5411": "Grocery",
}

# Field catalogue the rules builder may reference. Types drive validation.
RULE_FIELDS: dict[str, dict] = {
    "amount_usd": {"type": "number", "description": "Order amount in USD"},
    "billing_country": {"type": "string", "description": "ISO-2 billing country"},
    "ip_country": {"type": "string", "description": "ISO-2 country of the buyer's IP"},
    "card_bin_country": {"type": "string", "description": "ISO-2 issuing country of the card BIN"},
    "billing_shipping_mismatch": {"type": "boolean", "description": "Billing and shipping addresses differ"},
    "mcc": {"type": "string", "description": "Merchant category code"},
    "account_age_days": {"type": "number", "description": "Days since the buyer's account was created"},
    "email_age_days": {"type": "number", "description": "Days since the email was first seen (third-party signal)"},
    "device_age_days": {"type": "number", "description": "Days since the device was first seen"},
    "is_new_device": {"type": "boolean", "description": "First time this device is seen for the account"},
    "proxy_detected": {"type": "boolean", "description": "IP is a known proxy, VPN or TOR exit"},
    "velocity_1h": {"type": "number", "description": "Orders from this card in the last hour"},
    "velocity_24h": {"type": "number", "description": "Orders from this card in the last 24 hours"},
    "avs_result": {"type": "string", "description": "Address verification: match, partial, no_match"},
    "cvv_result": {"type": "string", "description": "CVV check: match, no_match, not_provided"},
    "prior_chargebacks": {"type": "number", "description": "Chargebacks on this account in the last 12 months"},
}

OPERATORS = {
    "number": [">", ">=", "<", "<=", "==", "!="],
    "string": ["==", "!=", "in", "not_in"],
    "boolean": ["=="],
}


@dataclass
class Transaction:
    transaction_id: str
    customer_id: str
    device_id: str
    amount_usd: float
    billing_country: str
    ip_country: str
    card_bin_country: str
    billing_shipping_mismatch: bool
    mcc: str
    account_age_days: int
    email_age_days: int
    device_age_days: int
    is_new_device: bool
    proxy_detected: bool
    velocity_1h: int
    velocity_24h: int
    avs_result: str
    cvv_result: str
    prior_chargebacks: int
    is_fraud: bool  # ground-truth label (known after the fact; hidden from agents)
    status: str  # "settled" (historical) or "pending_review"


def _make_txn(i: int, rng: random.Random, status: str, fraud_rate: float = 0.18) -> Transaction:
    fraud = rng.random() < fraud_rate
    billing = rng.choice(COUNTRIES)
    if fraud:
        ip_country = rng.choice(list(HIGH_RISK_COUNTRIES) + [billing]) if rng.random() < 0.7 else billing
        amount = round(rng.uniform(250, 2400), 2)
        mcc = rng.choice(["5732", "6051", "4722", "5999"])
        account_age = rng.randint(0, 20)
        email_age = rng.randint(0, 30)
        device_age = rng.randint(0, 3)
        new_device = rng.random() < 0.8
        proxy = rng.random() < 0.55
        v1h = rng.randint(1, 6)
        v24 = v1h + rng.randint(0, 8)
        avs = rng.choice(["no_match", "partial", "match"])
        cvv = rng.choice(["no_match", "not_provided", "match"])
        mismatch = rng.random() < 0.7
        chargebacks = rng.choice([0, 0, 1, 2])
    else:
        # Legitimate traffic overlaps fraud on every signal some of the time
        # (travellers on VPNs, brand-new customers, big-ticket electronics),
        # so no single rule is perfect.
        newcomer = rng.random() < 0.12
        ip_country = billing if rng.random() < 0.85 else rng.choice(COUNTRIES)
        amount = round(rng.lognormvariate(4.6, 1.0), 2)
        mcc = rng.choice(list(MCCS))
        account_age = rng.randint(0, 25) if newcomer else rng.randint(30, 2500)
        email_age = rng.randint(1, 60) if newcomer else rng.randint(90, 4000)
        device_age = rng.randint(0, 3) if newcomer else rng.randint(5, 900)
        new_device = newcomer or rng.random() < 0.15
        proxy = rng.random() < 0.10
        v1h = rng.choice([0, 0, 0, 1, 2, 5])
        v24 = v1h + rng.choice([0, 1, 2, 4])
        avs = rng.choice(["match", "match", "match", "partial", "no_match"])
        cvv = rng.choice(["match", "match", "match", "match", "not_provided", "no_match"])
        mismatch = rng.random() < 0.15
        chargebacks = 0 if rng.random() < 0.95 else 1
    return Transaction(
        transaction_id=f"txn_{i:05d}",
        customer_id=f"cus_{rng.randint(1000, 1400):04d}",
        device_id=f"dev_{rng.randint(10000, 99999)}",
        amount_usd=amount,
        billing_country=billing,
        ip_country=ip_country,
        card_bin_country=billing if rng.random() < 0.9 else rng.choice(COUNTRIES),
        billing_shipping_mismatch=mismatch,
        mcc=mcc,
        account_age_days=account_age,
        email_age_days=email_age,
        device_age_days=device_age,
        is_new_device=new_device,
        proxy_detected=proxy,
        velocity_1h=v1h,
        velocity_24h=v24,
        avs_result=avs,
        cvv_result=cvv,
        prior_chargebacks=chargebacks,
        is_fraud=fraud,
        status=status,
    )


def _build() -> tuple[list[Transaction], list[Transaction]]:
    rng = random.Random(SEED)
    history = [_make_txn(i, rng, "settled") for i in range(1, 501)]
    # The review queue is pre-filtered by rules, so it is richer in fraud.
    queue = [_make_txn(i, rng, "pending_review", fraud_rate=0.35) for i in range(9001, 9021)]
    return history, queue


HISTORY, REVIEW_QUEUE = _build()
_BY_ID = {t.transaction_id: t for t in HISTORY + REVIEW_QUEUE}

# Rules already live in the (simulated) rules engine.
EXISTING_RULES: list[dict] = [
    {
        "name": "high_velocity_card",
        "description": "Card used more than 4 times in an hour",
        "logic": "all",
        "conditions": [{"field": "velocity_1h", "op": ">", "value": 4}],
        "action": "review",
        "score": 40,
    },
    {
        "name": "cvv_fail_high_amount",
        "description": "CVV mismatch on orders over $500",
        "logic": "all",
        "conditions": [
            {"field": "cvv_result", "op": "==", "value": "no_match"},
            {"field": "amount_usd", "op": ">", "value": 500},
        ],
        "action": "decline",
        "score": 80,
    },
]


def get_txn(transaction_id: str) -> Transaction | None:
    return _BY_ID.get(transaction_id)


def public_view(t: Transaction) -> dict:
    """Transaction fields an agent may see: everything except the fraud label."""
    d = asdict(t)
    d.pop("is_fraud")
    d["mcc_description"] = MCCS.get(t.mcc, "Unknown")
    return d


def customer_history(customer_id: str) -> dict:
    txns = [t for t in HISTORY if t.customer_id == customer_id]
    return {
        "customer_id": customer_id,
        "settled_orders": len(txns),
        "total_spend_usd": round(sum(t.amount_usd for t in txns), 2),
        "confirmed_fraud_orders": sum(t.is_fraud for t in txns),
        "countries_seen": sorted({t.billing_country for t in txns}),
    }


def third_party_signals(t: Transaction) -> dict:
    """Simulated identity-intelligence vendor response (email, phone, IP reputation)."""
    rng = random.Random(zlib.crc32(t.transaction_id.encode()))
    email_risk = 85 if t.email_age_days < 14 else 40 if t.email_age_days < 90 else 10
    ip_risk = 90 if t.proxy_detected else 55 if t.ip_country != t.billing_country else 15
    return {
        "vendor": "identity-intel (simulated)",
        "email_first_seen_days": t.email_age_days,
        "email_risk_score": email_risk,
        "phone_carrier_type": "voip" if t.is_fraud and rng.random() < 0.6 else "mobile",
        "ip_reputation_score": ip_risk,
        "ip_is_proxy": t.proxy_detected,
        "ip_country": t.ip_country,
    }


def device_intel(t: Transaction) -> dict:
    return {
        "device_id": t.device_id,
        "device_age_days": t.device_age_days,
        "is_new_device_for_account": t.is_new_device,
        "accounts_on_device_30d": 4 if t.is_fraud and t.is_new_device else 1,
    }

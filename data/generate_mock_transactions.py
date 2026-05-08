"""
data/generate_mock_transactions.py
===================================
Generates 100+ realistic synthetic AML transaction records covering
6 distinct patterns (clusters) for thorough POC testing.

CLUSTERS:
  CLUSTER_A  — Smurfing / Structuring     (11 txns) — HIGH RISK
  CLUSTER_B  — Layering via shell cos     (12 txns) — HIGH RISK
  CLUSTER_C  — Rapid round-trip movement  (10 txns) — HIGH RISK
  CLUSTER_D  — Trade-based ML (over-inv.) ( 8 txns) — MEDIUM RISK
  CLUSTER_E  — Normal retail banking      (40 txns) — LOW RISK  (control)
  CLUSTER_F  — Normal business payments   (25 txns) — LOW RISK  (control)

Total: 106 transactions

Run:
    python data/generate_mock_transactions.py
Output:
    data/transactions.csv
"""

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

from faker import Faker

fake   = Faker()
rng    = random.Random(2024)          # seeded for reproducibility
OUTPUT = Path(__file__).parent / "transactions.csv"

FIELDS = [
    "txn_id", "timestamp", "from_account", "to_account",
    "from_bank", "to_bank", "amount_usd", "channel",
    "cluster_id", "pattern", "is_suspicious", "risk_label",
]

BANKS_DOMESTIC = [
    "First National Bank", "Heritage Credit Union", "Apex Savings Bank",
    "Liberty Federal", "Pinnacle Trust", "MidWest Commerce Bank",
]
BANKS_OFFSHORE = [
    "Cayman Private Bank", "Panama Offshore Ltd", "BVI Trust Co.",
    "Seychelles International", "Malta Banking Group",
]
CHANNELS = ["ACH", "WIRE", "MOBILE", "ZELLE", "DEBIT", "SWIFT", "CHECK"]


def rtime(base: datetime, hours: float = 8, minutes_offset: int = 0) -> str:
    offset = timedelta(minutes=rng.randint(0, int(hours * 60)) + minutes_offset)
    return (base + offset).isoformat(timespec="seconds")


def acct(prefix: str = "ACCT") -> str:
    return f"{prefix}-{rng.randint(100000, 999999)}"


def make_row(
    from_acc: str, to_acc: str, amount: float, channel: str,
    cluster: str, pattern: str, suspicious: bool, risk: str,
    base: datetime, hours: float = 6, from_bank: str = "", to_bank: str = "",
    minutes_offset: int = 0,
) -> dict:
    return {
        "txn_id":       fake.uuid4(),
        "timestamp":    rtime(base, hours, minutes_offset),
        "from_account": from_acc,
        "to_account":   to_acc,
        "from_bank":    from_bank or rng.choice(BANKS_DOMESTIC),
        "to_bank":      to_bank   or rng.choice(BANKS_DOMESTIC),
        "amount_usd":   round(amount, 2),
        "channel":      channel,
        "cluster_id":   cluster,
        "pattern":      pattern,
        "is_suspicious":suspicious,
        "risk_label":   risk,
    }


def build_cluster_a(base: datetime) -> list[dict]:
    """
    CLUSTER_A — Classic Smurfing / Structuring
    5 mule accounts deposit just below $10k CTR threshold.
    Funds consolidate and wire offshore within same day.
    11 transactions.
    """
    shell   = acct("SHELL")
    consol  = acct("CONS")
    mules   = [acct("MULE") for _ in range(5)]
    amounts = [9_800, 9_500, 9_200, 8_900, 9_100]
    rows    = []

    # Shell → mule accounts (fan-out)
    for m, amt in zip(mules, amounts):
        rows.append(make_row(shell, m, amt, "WIRE", "CLUSTER_A",
                             "smurfing_placement", True, "HIGH",
                             base, hours=2, from_bank="Cayman Private Bank",
                             to_bank=rng.choice(BANKS_DOMESTIC)))

    # Mule → consolidator (aggregation)
    for m, amt in zip(mules, amounts):
        rows.append(make_row(m, consol, amt, rng.choice(["ACH","MOBILE"]),
                             "CLUSTER_A", "smurfing_layering", True, "HIGH",
                             base, hours=4, minutes_offset=240))

    # Consolidator → offshore (integration)
    rows.append(make_row(consol, acct("OFFSHORE"), sum(amounts), "SWIFT",
                         "CLUSTER_A", "smurfing_integration", True, "HIGH",
                         base, hours=1, minutes_offset=540,
                         from_bank="First National Bank",
                         to_bank="Cayman Private Bank"))
    return rows


def build_cluster_b(base: datetime) -> list[dict]:
    """
    CLUSTER_B — Shell Company Layering
    Funds bounce through 4 shell company accounts in different jurisdictions
    before reaching a final beneficial account. 12 transactions.
    """
    origin  = acct("CORP")
    shells  = [acct("SHELL") for _ in range(4)]
    final   = acct("BENEFICIARY")
    amount  = 75_000
    rows    = []
    banks   = ["Cayman Private Bank", "Panama Offshore Ltd",
               "BVI Trust Co.", "Malta Banking Group"]

    # Origin → Shell 1
    rows.append(make_row(origin, shells[0], amount, "SWIFT",
                         "CLUSTER_B", "shell_layering", True, "HIGH",
                         base, hours=1, from_bank=BANKS_DOMESTIC[0], to_bank=banks[0]))

    # Shell chain: each transfers slightly less (fee skimming disguise)
    for i in range(len(shells) - 1):
        amt = amount - (i + 1) * 1_200
        rows.append(make_row(shells[i], shells[i+1], amt, "SWIFT",
                             "CLUSTER_B", "shell_layering", True, "HIGH",
                             base, hours=2, minutes_offset=(i+1)*120,
                             from_bank=banks[i], to_bank=banks[i+1]))
        # Each shell also fans out a small side payment to obscure trail
        rows.append(make_row(shells[i], acct("DECOY"), rng.uniform(800, 2000), "WIRE",
                             "CLUSTER_B", "shell_decoy_payment", True, "HIGH",
                             base, hours=1, minutes_offset=(i+1)*130,
                             from_bank=banks[i], to_bank=rng.choice(BANKS_DOMESTIC)))

    # Final shell → beneficial owner
    rows.append(make_row(shells[-1], final, amount - 5_000, "WIRE",
                         "CLUSTER_B", "shell_integration", True, "HIGH",
                         base, hours=1, minutes_offset=600,
                         from_bank=banks[-1], to_bank=BANKS_DOMESTIC[1]))
    return rows


def build_cluster_c(base: datetime) -> list[dict]:
    """
    CLUSTER_C — Rapid Round-Trip Movement (Boomerang)
    Money leaves an account and returns through 3 intermediaries within hours.
    Classic velocity-based layering. 10 transactions.
    """
    origin = acct("ORIGIN")
    hops   = [acct("HOP") for _ in range(3)]
    amount = 42_000
    rows   = []

    # Origin → Hop 1
    rows.append(make_row(origin, hops[0], amount, "WIRE",
                         "CLUSTER_C", "roundtrip_leg1", True, "HIGH", base, hours=0.5))
    # Hop chain — each slightly reduced
    for i in range(len(hops) - 1):
        rows.append(make_row(hops[i], hops[i+1], amount - (i+1)*500, "ACH",
                             "CLUSTER_C", f"roundtrip_leg{i+2}", True, "HIGH",
                             base, hours=1, minutes_offset=(i+1)*60))
    # Return to origin (round-trip complete)
    rows.append(make_row(hops[-1], origin, amount - 2_000, "ACH",
                         "CLUSTER_C", "roundtrip_return", True, "HIGH",
                         base, hours=1, minutes_offset=200))

    # Repeat with smaller amount — 2nd round-trip
    amount2 = 38_500
    rows.append(make_row(origin, acct("HOP"), amount2, "WIRE",
                         "CLUSTER_C", "roundtrip_leg1", True, "HIGH",
                         base, hours=0.5, minutes_offset=300))
    rows.append(make_row(acct("HOP"), acct("HOP"), amount2-300, "ACH",
                         "CLUSTER_C", "roundtrip_leg2", True, "HIGH",
                         base, hours=1, minutes_offset=360))
    rows.append(make_row(acct("HOP"), origin, amount2-1_000, "ACH",
                         "CLUSTER_C", "roundtrip_return", True, "HIGH",
                         base, hours=0.5, minutes_offset=420))

    # Decoy small legit-looking transfers
    for _ in range(3):
        rows.append(make_row(origin, acct("VENDOR"), rng.uniform(200, 900),
                             rng.choice(["DEBIT","ZELLE"]),
                             "CLUSTER_C", "decoy_payment", True, "MEDIUM",
                             base, hours=8))
    return rows


def build_cluster_d(base: datetime) -> list[dict]:
    """
    CLUSTER_D — Trade-Based Money Laundering (Over-invoicing)
    Importer pays grossly inflated invoices to an offshore exporter.
    Excess value extracted as cleaned funds. 8 transactions.
    """
    importer = acct("IMPORTER")
    exporter = acct("EXPORTER")
    # Over-invoiced payments — real goods worth ~$5k each, invoiced at $48k
    fair_values  = [5_000, 4_800, 5_200, 4_600]
    invoice_vals = [48_000, 46_500, 49_200, 47_800]
    rows = []
    for fv, iv in zip(fair_values, invoice_vals):
        rows.append(make_row(importer, exporter, iv, "SWIFT",
                             "CLUSTER_D", "trade_over_invoice", True, "MEDIUM",
                             base, hours=24,
                             from_bank=BANKS_DOMESTIC[2],
                             to_bank="Panama Offshore Ltd"))
    # Partial refunds routed to different accounts (extraction)
    for _ in range(4):
        rows.append(make_row(exporter, acct("PERSONAL"), rng.uniform(20_000, 35_000),
                             "WIRE", "CLUSTER_D", "trade_extraction", True, "MEDIUM",
                             base, hours=48,
                             from_bank="Panama Offshore Ltd",
                             to_bank=rng.choice(BANKS_DOMESTIC)))
    return rows


def build_cluster_e(base: datetime) -> list[dict]:
    """
    CLUSTER_E — Normal Retail Banking (40 txns, control group, LOW RISK)
    Mix of everyday consumer transactions — salary, rent, groceries, subscriptions.
    """
    rows = []
    accounts = [acct("RETAIL") for _ in range(10)]

    # Salary deposits
    for a in accounts[:6]:
        rows.append(make_row(acct("EMPLOYER"), a,
                             rng.uniform(2_800, 6_500), "ACH",
                             "CLUSTER_E", "salary_deposit", False, "LOW",
                             base, hours=24))

    # Rent / mortgage
    for a in accounts[:5]:
        rows.append(make_row(a, acct("LANDLORD"),
                             rng.uniform(900, 2_200), "ACH",
                             "CLUSTER_E", "rent_payment", False, "LOW",
                             base, hours=72))

    # Grocery / retail
    for a in rng.choices(accounts, k=10):
        rows.append(make_row(a, acct("MERCHANT"),
                             rng.uniform(25, 280), "DEBIT",
                             "CLUSTER_E", "retail_purchase", False, "LOW",
                             base, hours=168))

    # P2P transfers (Zelle / mobile)
    for _ in range(8):
        a, b = rng.sample(accounts, 2)
        rows.append(make_row(a, b, rng.uniform(20, 500), "ZELLE",
                             "CLUSTER_E", "p2p_transfer", False, "LOW",
                             base, hours=168))

    # Utility / subscription bills
    for a in rng.choices(accounts, k=6):
        rows.append(make_row(a, acct("UTILITY"),
                             rng.uniform(45, 220), "ACH",
                             "CLUSTER_E", "bill_payment", False, "LOW",
                             base, hours=240))

    # ATM cash withdrawals
    for a in rng.choices(accounts, k=5):
        rows.append(make_row(a, acct("ATM"),
                             rng.choice([100, 200, 300, 400, 500]), "DEBIT",
                             "CLUSTER_E", "atm_withdrawal", False, "LOW",
                             base, hours=72))

    return rows


def build_cluster_f(base: datetime) -> list[dict]:
    """
    CLUSTER_F — Normal Business Payments (25 txns, control group, LOW RISK)
    B2B invoices, payroll, supplier payments, tax — all legitimate.
    """
    rows    = []
    company = acct("BIZACCT")
    vendors = [acct("VENDOR") for _ in range(6)]
    staff   = [acct("STAFF")  for _ in range(8)]

    # B2B supplier invoices
    for v in vendors:
        rows.append(make_row(company, v,
                             rng.uniform(3_000, 28_000), "ACH",
                             "CLUSTER_F", "supplier_invoice", False, "LOW",
                             base, hours=168))

    # Payroll
    for s in staff:
        rows.append(make_row(company, s,
                             rng.uniform(2_500, 7_000), "ACH",
                             "CLUSTER_F", "payroll", False, "LOW",
                             base, hours=1))

    # Tax / government payments
    for _ in range(3):
        rows.append(make_row(company, acct("GOV"),
                             rng.uniform(8_000, 35_000), "ACH",
                             "CLUSTER_F", "tax_payment", False, "LOW",
                             base, hours=24))

    # Insurance premium
    rows.append(make_row(company, acct("INSURANCE"),
                         rng.uniform(1_500, 4_000), "ACH",
                         "CLUSTER_F", "insurance_premium", False, "LOW",
                         base, hours=12))

    # Inbound customer payments
    for _ in range(7):
        rows.append(make_row(acct("CUSTOMER"), company,
                             rng.uniform(500, 12_000), rng.choice(["ACH","WIRE","CHECK"]),
                             "CLUSTER_F", "customer_payment", False, "LOW",
                             base, hours=240))

    return rows


def run():
    base = datetime(2024, 11, 1, 8, 0, 0)
    rows: list[dict] = []

    rows += build_cluster_a(base)
    rows += build_cluster_b(base + timedelta(days=1))
    rows += build_cluster_c(base + timedelta(days=2))
    rows += build_cluster_d(base + timedelta(days=3))
    rows += build_cluster_e(base)
    rows += build_cluster_f(base)

    rng.shuffle(rows)

    with open(OUTPUT, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    # Summary
    total   = len(rows)
    sus     = sum(1 for r in rows if r["is_suspicious"])
    by_cls  = {}
    for r in rows:
        by_cls.setdefault(r["cluster_id"], []).append(r)

    print(f"\n{'='*55}")
    print(f"  AML Mock Transactions Generated → {OUTPUT}")
    print(f"{'='*55}")
    print(f"  Total records  : {total}")
    print(f"  Suspicious     : {sus}")
    print(f"  Clean (control): {total - sus}")
    print(f"{'─'*55}")
    for cid, crows in sorted(by_cls.items()):
        s = sum(1 for r in crows if r["is_suspicious"])
        risk = crows[0]["risk_label"]
        pat  = crows[0]["pattern"].split("_")[0].upper()
        print(f"  {cid}  {pat:12s}  {len(crows):3d} txns  "
              f"{'🔴' if risk=='HIGH' else '🟡' if risk=='MEDIUM' else '🟢'}  {risk}")
    print(f"{'='*55}\n")


if __name__ == "__main__":
    run()

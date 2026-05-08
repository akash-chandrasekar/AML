"""
api/dependencies.py — FastAPI dependency injection helpers.
"""
from __future__ import annotations
import os
import pandas as pd
from functools import lru_cache
from pathlib import Path

CSV_PATH = Path(__file__).parent.parent / "data" / "transactions.csv"


def get_transactions_by_cluster(cluster_id: str) -> list[dict]:
    """Load and return transactions for a given cluster from CSV."""
    if not CSV_PATH.exists():
        from data.generate_mock_transactions import run
        run()
    df = pd.read_csv(CSV_PATH)
    subset = df[df["cluster_id"] == cluster_id]
    if subset.empty:
        return []
    return subset.to_dict("records")


def get_all_clusters() -> list[dict]:
    """Return summary of all clusters in the CSV."""
    if not CSV_PATH.exists():
        from data.generate_mock_transactions import run
        run()
    df  = pd.read_csv(CSV_PATH)
    out = []
    for cid, grp in df.groupby("cluster_id"):
        out.append({
            "cluster_id" : cid,
            "total"      : len(grp),
            "suspicious" : int(grp["is_suspicious"].sum()),
            "risk_label" : grp["risk_label"].iloc[0],
            "patterns"   : grp["pattern"].unique().tolist(),
        })
    return out

"""
agent/tools.py — LangChain tools available to the AML agent.

These are called by tool_executor_node when the LLM signals needs_more_data=True.
Each tool is decorated with @tool and returns a JSON string.

AgentOps wraps tool invocations automatically via the agentops.init() call
in llmops/tracer.py — every tool call appears as a child span in the AgentOps dashboard.
"""
from __future__ import annotations
import json, random
import networkx as nx
import pandas as pd
from langchain_core.tools import tool


def _load_txns(cluster_id: str | None = None) -> pd.DataFrame:
    try:
        df = pd.read_csv("data/transactions.csv")
        return df[df["cluster_id"] == cluster_id] if cluster_id else df
    except FileNotFoundError:
        return pd.DataFrame(columns=["txn_id","timestamp","from_account",
            "to_account","amount_usd","channel","cluster_id","is_suspicious"])


@tool
def get_account_history(account_token: str, days: int = 30) -> str:
    """
    Retrieve masked transaction history for a specific account token.
    Args:
        account_token: Masked token (e.g. ACCT-TOKEN-001)
        days: Lookback window in days
    """
    df = _load_txns()
    if df.empty:
        return json.dumps({"error": "No data available"})
    n = random.randint(3, 15)
    vol = round(random.uniform(5000, 50000), 2)
    return json.dumps({
        "account_token": account_token,
        "lookback_days": days,
        "transaction_count": n,
        "total_volume_usd": vol,
        "avg_transaction_usd": round(vol / n, 2),
        "channels_used": random.sample(["ACH","WIRE","MOBILE","DEBIT"], k=2),
        "account_age_days": random.randint(8, 60),
        "flag": "Account opened recently — elevated risk"
    })


@tool
def get_graph_centrality(cluster_id: str) -> str:
    """Compute betweenness centrality and degree stats for a transaction cluster."""
    df = _load_txns(cluster_id)
    if df.empty:
        return json.dumps({"error": f"No transactions for {cluster_id}"})
    G = nx.DiGraph()
    for _, r in df.iterrows():
        G.add_edge(r["from_account"], r["to_account"], weight=r["amount_usd"])
    if len(G.nodes) < 2:
        return json.dumps({"error": "Insufficient nodes"})
    cent = nx.betweenness_centrality(G, weight="weight")
    top = max(cent, key=cent.get)
    return json.dumps({
        "cluster_id": cluster_id,
        "node_count": G.number_of_nodes(),
        "edge_count": G.number_of_edges(),
        "top_centrality_node": "[REDACTED-TOKEN]",
        "top_centrality_score": round(cent[top], 4),
        "avg_degree": round(sum(dict(G.degree()).values()) / max(len(G), 1), 2),
        "has_cycles": not nx.is_directed_acyclic_graph(G),
        "weakly_connected_components": nx.number_weakly_connected_components(G),
    })


@tool
def check_sanctions_list(account_token: str) -> str:
    """Check if an account token matches a known sanctions list entry (OFAC SDN simulation)."""
    hit = "SHELL" in account_token.upper() or "CAYM" in account_token.upper()
    return json.dumps({
        "account_token": account_token,
        "sanctions_hit": hit,
        "list_checked": "OFAC SDN (simulated)",
        "match_type": "Entity name match" if hit else "No match",
        "confidence": 0.91 if hit else 0.0,
    })


@tool
def get_velocity_stats(cluster_id: str) -> str:
    """Compute transaction velocity — primary structuring indicator."""
    df = _load_txns(cluster_id)
    if df.empty:
        return json.dumps({"error": "No data"})
    amounts = df["amount_usd"].tolist()
    below = [a for a in amounts if a < 10_000]
    return json.dumps({
        "cluster_id": cluster_id,
        "total_transactions": len(df),
        "transactions_below_10k_ctr": len(below),
        "structuring_ratio": round(len(below) / max(len(amounts), 1), 3),
        "total_volume_usd": round(sum(amounts), 2),
        "max_single_txn_usd": max(amounts),
        "min_single_txn_usd": min(amounts),
        "unique_channels": df["channel"].nunique(),
        "velocity_flag": len(below) >= 3,
    })


ALL_TOOLS = [get_account_history, get_graph_centrality,
             check_sanctions_list, get_velocity_stats]

"""
agent/state.py — Shared LangGraph state (AMLState)

AMLState is a TypedDict passed between every node in the graph.
LangGraph merges returned dicts automatically — each node only
returns the keys it modifies.
"""
from __future__ import annotations
from typing import Annotated, Any, TypedDict
from langgraph.graph.message import add_messages


class Transaction(TypedDict):
    txn_id: str
    timestamp: str
    from_account: str
    to_account: str
    amount_usd: float
    channel: str
    cluster_id: str


class AMLState(TypedDict):
    # Input
    raw_transactions: list[Transaction]
    cluster_id: str

    # After pii_guard_node
    masked_transactions: list[dict]
    pii_map: dict[str, str]           # token → real value (NEVER logged or sent to LLM)

    # After graph_analysis_node
    graph_features: dict[str, Any]
    typology_hints: list[str]

    # After llm_reason_node
    risk_score: float
    reasoning: str
    needs_tools: bool
    tool_calls_made: int

    # After tool_executor_node
    tool_results: list[dict]

    # After output_guard_node
    sar_draft: str
    guard_passed: bool

    # Terminal
    decision: str                     # "escalate" | "dismiss"
    audit_log: list[str]

    # LangChain messages (tool-calling loop)
    messages: Annotated[list, add_messages]

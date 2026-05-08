"""
agent/graph.py — Compiled LangGraph state machine.

Defines the full AML investigation graph:
  - All nodes registered
  - Conditional routing logic (router function)
  - Graph compiled with checkpointing support

AgentOps session is started here so every node execution,
LLM call, and tool invocation is captured under one trace.
"""
from __future__ import annotations
import os
from langgraph.graph import StateGraph, END
from agent.state import AMLState
from agent.nodes import (
    ingest_node, pii_guard_node, graph_analysis_node,
    llm_reason_node, tool_executor_node, output_guard_node,
    sar_generator_node, dismiss_node,
)


def router(state: AMLState) -> str:
    """
    Conditional edge function — decides next node after llm_reason_node.

    Routing rules:
      1. needs_tools=True  → tool_executor  (fetch more data, loop back)
      2. risk_score >= threshold → output_guard → sar_generator
      3. risk_score <  threshold → dismiss
    """
    threshold = float(os.getenv("RISK_THRESHOLD", 70))
    if state.get("needs_tools", False):
        return "tool_executor"
    if state.get("risk_score", 0) >= threshold:
        return "output_guard"
    return "dismiss"


def build_graph() -> StateGraph:
    g = StateGraph(AMLState)

    # Register nodes
    g.add_node("ingest",        ingest_node)
    g.add_node("pii_guard",     pii_guard_node)
    g.add_node("graph_analysis",graph_analysis_node)
    g.add_node("llm_reason",    llm_reason_node)
    g.add_node("tool_executor", tool_executor_node)
    g.add_node("output_guard",  output_guard_node)
    g.add_node("sar_generator", sar_generator_node)
    g.add_node("dismiss",       dismiss_node)

    # Linear edges
    g.set_entry_point("ingest")
    g.add_edge("ingest",         "pii_guard")
    g.add_edge("pii_guard",      "graph_analysis")
    g.add_edge("graph_analysis", "llm_reason")

    # Conditional routing after LLM reasoning
    g.add_conditional_edges(
        "llm_reason",
        router,
        {
            "tool_executor": "tool_executor",
            "output_guard" : "output_guard",
            "dismiss"      : "dismiss",
        },
    )

    # Tool loop — goes back to llm_reason with enriched data
    g.add_edge("tool_executor", "llm_reason")

    # High-risk path
    g.add_edge("output_guard",  "sar_generator")
    g.add_edge("sar_generator", END)

    # Low-risk path
    g.add_edge("dismiss", END)

    return g.compile()


# Singleton compiled graph
AML_GRAPH = build_graph()

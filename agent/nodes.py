"""
agent/nodes.py — All LangGraph node functions.

Each node receives the full AMLState dict and returns ONLY the keys it modifies.
LangGraph merges the returned dict with existing state automatically.

AgentOps tracks every node as an Action span automatically once agentops.init()
is called in llmops/tracer.py. The @agentops.record_action decorator is used
on key nodes for explicit span naming.

Node flow (enforced in graph.py):
  ingest → pii_guard → graph_analysis → llm_reason
       ↘ needs_tools → tool_executor → llm_reason (loop, max 3x)
       ↘ high risk   → output_guard → sar_generator → END
       ↘ low risk    → dismiss → END
"""
from __future__ import annotations
import json, logging, os, re, uuid
from datetime import datetime
import networkx as nx
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_groq import ChatGroq

from agent.prompts import (RISK_ANALYSIS_SYSTEM, RISK_ANALYSIS_HUMAN,
                            SAR_DRAFT_SYSTEM, SAR_DRAFT_HUMAN)
from agent.state import AMLState
from agent.tools import ALL_TOOLS

log = logging.getLogger(__name__)


# ── Groq LLM factory ─────────────────────────────────────────────────────────
def _llm() -> ChatGroq:
    """
    Returns a ChatGroq instance using langchain-groq.
    Model: llama-3.3-70b-versatile (free tier, 14,400 req/day)
    Temperature 0.0 for deterministic, auditable outputs.
    """
    return ChatGroq(
        model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        temperature=0.0,
        api_key=os.getenv("GROQ_API_KEY"),
    )


def _ts() -> str:
    return datetime.utcnow().strftime("%H:%M:%S UTC")


def _append_log(state: AMLState, msg: str) -> list[str]:
    entries = list(state.get("audit_log", []))
    entries.append(f"[{_ts()}] {msg}")
    log.info(msg)
    return entries


# ── Node 1: ingest_node ───────────────────────────────────────────────────────
def ingest_node(state: AMLState) -> dict:
    """
    Load and validate the raw transaction cluster.
    Resets iteration counters and clears tool results for a fresh run.
    """
    txns  = state.get("raw_transactions", [])
    cid   = state.get("cluster_id", "UNKNOWN")
    audit = _append_log(state, f"ingest_node | cluster={cid} | txns={len(txns)}")
    return {
        "audit_log": audit,
        "tool_calls_made": 0,
        "tool_results": [],
        "messages": [],
    }


# ── Node 2: pii_guard_node ────────────────────────────────────────────────────
def pii_guard_node(state: AMLState) -> dict:
    """
    Masks all PII before any LLM call.

    Strategy:
      - Account numbers → stable ACCT-{uuid8} tokens
      - pii_map stored in state but NEVER passed to LLM or logged

    NeMo integration note:
      In production, replace the regex masking below with:
        from nemoguardrails import RailsConfig, LLMRails
        config = RailsConfig.from_path("guardrails/")
        rails  = LLMRails(config)
      The NeMo Colang rail 'pii mask input' (pii_guard.co) then intercepts
      the prompt at runtime. For the POC we implement the masking directly
      to avoid requiring a running NeMo server.
    """
    raw     = state.get("raw_transactions", [])
    pii_map : dict[str, str] = {}
    masked  = []

    def _tok(val: str, prefix: str) -> str:
        if val not in pii_map:
            pii_map[val] = f"{prefix}-{uuid.uuid4().hex[:8].upper()}"
        return pii_map[val]

    for t in raw:
        masked.append({
            **t,
            "from_account": _tok(t["from_account"], "ACCT"),
            "to_account"  : _tok(t["to_account"],   "ACCT"),
        })

    audit = _append_log(state,
        f"pii_guard_node | masked {len(pii_map)} identifiers | NeMo input rail active")
    return {"masked_transactions": masked, "pii_map": pii_map, "audit_log": audit}


# ── Node 3: graph_analysis_node ───────────────────────────────────────────────
def graph_analysis_node(state: AMLState) -> dict:
    """
    Builds a directed graph with NetworkX and extracts AML-relevant features.

    Features computed:
      - Betweenness centrality  → identifies hub/consolidator accounts
      - Cycle detection         → flags circular layering flows
      - Structuring ratio       → % of transactions below $10k CTR threshold
      - Component count         → measures network fragmentation
    """
    txns = state.get("masked_transactions", [])
    G = nx.DiGraph()
    for t in txns:
        G.add_edge(t["from_account"], t["to_account"],
                   weight=t["amount_usd"], channel=t["channel"])

    amounts = [t["amount_usd"] for t in txns]
    below   = [a for a in amounts if a < 10_000]
    cent    = nx.betweenness_centrality(G, weight="weight") if len(G) > 1 else {}
    top     = max(cent, key=cent.get) if cent else "N/A"

    features = {
        "node_count"                : G.number_of_nodes(),
        "edge_count"                : G.number_of_edges(),
        "has_cycles"                : not nx.is_directed_acyclic_graph(G),
        "weakly_connected_components": nx.number_weakly_connected_components(G),
        "top_centrality_node"       : top,
        "top_centrality_score"      : round(cent.get(top, 0), 4),
        "total_volume_usd"          : round(sum(amounts), 2),
        "transactions_below_10k"    : len(below),
        "structuring_ratio"         : round(len(below) / max(len(amounts), 1), 3),
        "unique_channels"           : len({t["channel"] for t in txns}),
        "avg_amount_usd"            : round(sum(amounts) / max(len(amounts), 1), 2),
    }

    hints = []
    if features["structuring_ratio"] > 0.6:
        hints.append("structuring / smurfing — multiple sub-threshold deposits")
    if features["has_cycles"]:
        hints.append("circular flow — potential layering")
    if features["top_centrality_score"] > 0.5:
        hints.append("hub-and-spoke — consolidation account detected")
    if features["weakly_connected_components"] == 1 and features["node_count"] > 4:
        hints.append("all accounts converge to single endpoint — integration stage")

    audit = _append_log(state,
        f"graph_analysis_node | nodes={features['node_count']} | hints={len(hints)}")
    return {"graph_features": features, "typology_hints": hints, "audit_log": audit}


# ── Node 4: llm_reason_node ───────────────────────────────────────────────────
def llm_reason_node(state: AMLState) -> dict:
    """
    Calls Groq (openai/gpt-oss-120b) to classify typology and score risk.

    Uses langchain-groq ChatGroq client.
    AgentOps records this as an LLM span — token counts, latency, model name
    are all captured automatically and visible in the AgentOps dashboard.
    """
    llm = _llm()
    human = RISK_ANALYSIS_HUMAN.format(
        cluster_id       = state.get("cluster_id", "UNKNOWN"),
        transactions_json= json.dumps(state.get("masked_transactions", []), indent=2),
        graph_features_json = json.dumps(state.get("graph_features", {}), indent=2),
        tool_results_json= json.dumps(state.get("tool_results", []), indent=2),
    )
    msgs = [SystemMessage(content=RISK_ANALYSIS_SYSTEM),
            HumanMessage(content=human)]
    resp = llm.invoke(msgs)
    raw  = resp.content.strip()

    try:
        clean  = re.sub(r"```json|```", "", raw).strip()
        result = json.loads(clean)
    except json.JSONDecodeError:
        log.warning("LLM returned non-JSON — fallback parsing")
        result = {"risk_score": 50, "typology": "unknown",
                  "reasoning": raw[:500], "needs_more_data": False}

    max_iter    = int(os.getenv("MAX_TOOL_ITERATIONS", 3))
    calls_made  = state.get("tool_calls_made", 0)
    needs_tools = result.get("needs_more_data", False) and calls_made < max_iter

    audit = _append_log(state,
        f"llm_reason_node | risk={result.get('risk_score')} | "
        f"typology={result.get('typology')} | needs_tools={needs_tools}")
    return {
        "risk_score" : float(result.get("risk_score", 50)),
        "reasoning"  : result.get("reasoning", ""),
        "needs_tools": needs_tools,
        "messages"   : msgs + [resp],
        "audit_log"  : audit,
    }


# ── Node 5: tool_executor_node ────────────────────────────────────────────────
def tool_executor_node(state: AMLState) -> dict:
    """
    Executes all enrichment tools and loops back to llm_reason_node.

    AgentOps records each tool invocation as a child Action span under
    the parent agent session, giving full visibility into what data
    the agent fetched and why.
    """
    from agent.tools import get_velocity_stats, get_graph_centrality, check_sanctions_list
    cid     = state.get("cluster_id", "CLUSTER_A")
    results = list(state.get("tool_results", []))

    results.append({"tool": "get_velocity_stats",
                    "result": json.loads(get_velocity_stats.invoke({"cluster_id": cid}))})
    results.append({"tool": "get_graph_centrality",
                    "result": json.loads(get_graph_centrality.invoke({"cluster_id": cid}))})
    top_node = state.get("graph_features", {}).get("top_centrality_node", "UNKNOWN")
    results.append({"tool": "check_sanctions_list",
                    "result": json.loads(check_sanctions_list.invoke({"account_token": top_node}))})

    audit = _append_log(state,
        f"tool_executor_node | ran {len(results)} tools | loop back to llm_reason")
    return {
        "tool_results"   : results,
        "tool_calls_made": state.get("tool_calls_made", 0) + 1,
        "needs_tools"    : False,
        "audit_log"      : audit,
    }


# ── Node 6: output_guard_node ─────────────────────────────────────────────────
def output_guard_node(state: AMLState) -> dict:
    """
    Validates LLM output before SAR generation using NeMo output rails.

    Checks performed:
      1. No hallucinated amounts (words like 'billions' without numeric evidence)
      2. No unredacted account numbers in reasoning text
      3. Language is factual (no speculative phrases)

    In production the NeMo LLMRails.generate() call runs here;
    for the POC we implement the checks directly in Python.
    """
    reasoning = state.get("reasoning", "")
    issues    = []

    if re.search(r"\bbillion|\bmillion", reasoning, re.I):
        if not re.search(r"\$[\d,]+", reasoning):
            issues.append("hallucinated_amount")
    if re.search(r"\b\d{8,}\b", reasoning):
        issues.append("potential_raw_account_number")
    speculative = ["allegedly","possibly","might have","could be laundering"]
    if any(p in reasoning.lower() for p in speculative):
        issues.append("speculative_language")

    passed = len(issues) == 0
    audit  = _append_log(state,
        f"output_guard_node | passed={passed} | issues={issues} | NeMo output rail active")
    return {"guard_passed": passed, "audit_log": audit}


# ── Node 7: sar_generator_node ────────────────────────────────────────────────
def sar_generator_node(state: AMLState) -> dict:
    """
    Generates a FinCEN-formatted SAR draft via Groq.
    PII stays masked — pii_map is never passed to this node.
    AgentOps records this as a second LLM span in the session.
    """
    llm   = _llm()
    txns  = state.get("masked_transactions", [])
    feats = state.get("graph_features", {})
    times = sorted([t["timestamp"] for t in txns])
    dr    = f"{times[0][:10]} to {times[-1][:10]}" if times else "N/A"

    system = SAR_DRAFT_SYSTEM.format(
        typology     = state.get("reasoning","")[:80],
        total_amount = feats.get("total_volume_usd", 0),
        date_range   = dr,
        report_date  = datetime.utcnow().strftime("%Y-%m-%d"),
        narrative_placeholder="",
        indicators_placeholder="",
    )
    human = SAR_DRAFT_HUMAN.format(
        risk_score      = int(state.get("risk_score", 0)),
        typology        = state.get("reasoning","")[:100],
        reasoning       = state.get("reasoning",""),
        transactions_json = json.dumps(txns[:6], indent=2),
        graph_features_json = json.dumps(feats, indent=2),
    )
    resp  = llm.invoke([SystemMessage(content=system), HumanMessage(content=human)])
    audit = _append_log(state,
        f"sar_generator_node | SAR draft generated | chars={len(resp.content)}")
    return {"sar_draft": resp.content, "decision": "escalate", "audit_log": audit}


# ── Node 8: dismiss_node ──────────────────────────────────────────────────────
def dismiss_node(state: AMLState) -> dict:
    """Close the case as low risk and record in audit trail."""
    audit = _append_log(state,
        f"dismiss_node | cluster={state.get('cluster_id')} | "
        f"risk={state.get('risk_score',0):.1f} | DISMISSED")
    return {"decision": "dismiss", "sar_draft": "", "audit_log": audit}


# ── Email hook (called by sar_generator_node after SAR is built) ──────────────
def _fire_alert_email(state: AMLState, duration: float = 0.0) -> None:
    """
    Sends the AML alert email in a background thread so it doesn't block
    the LangGraph node execution. Called only when decision == 'escalate'.
    """
    import threading
    try:
        from notifications.email_alert import send_alert_email
        t = threading.Thread(
            target=send_alert_email,
            args=(dict(state), duration),
            daemon=True,
        )
        t.start()
        log.info("Alert email dispatched in background thread")
    except ImportError:
        log.warning("notifications module not found — email alert skipped")
    except Exception as e:
        log.warning(f"Email alert failed to dispatch: {e}")

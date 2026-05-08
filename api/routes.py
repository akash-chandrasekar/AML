"""
api/routes.py — All FastAPI route handlers.

Endpoints:
  GET  /health                      — system health check
  GET  /clusters                    — list all transaction clusters
  GET  /clusters/{cluster_id}       — get transactions for a cluster
  POST /investigate                 — run full AML investigation
  POST /investigate/batch           — run investigation on multiple clusters
  POST /alert/test                  — send a test alert email
  POST /alert/config                — update alert email config at runtime
  GET  /transactions/csv            — download the full transaction CSV
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query
from fastapi.responses import FileResponse

from agent.graph import AML_GRAPH
from api.dependencies import get_all_clusters, get_transactions_by_cluster
from api.schemas import (
    AlertConfigRequest,
    ClusterSummary,
    HealthResponse,
    InvestigateRequest,
    InvestigateResponse,
    TransactionListResponse,
    ManualAlertRequest,
)
from llmops.mlflow_logger import log_investigation_run
from llmops.tracer import InvestigationSession
from notifications.email_alert import send_alert_email_async

log    = logging.getLogger(__name__)
router = APIRouter()

CSV_PATH = Path(__file__).parent.parent / "data" / "transactions.csv"


# ── Helper ────────────────────────────────────────────────────────────────────
def _run_investigation(
    cluster_id: str,
    transactions: list[dict],
    risk_threshold: int = 70,
) -> tuple[dict[str, Any], float]:
    """
    Execute the LangGraph AML graph synchronously.
    Returns (final_state, duration_seconds).
    """
    os.environ["RISK_THRESHOLD"] = str(risk_threshold)
    initial_state: dict[str, Any] = {
        "raw_transactions": transactions,
        "cluster_id"      : cluster_id,
        "audit_log"       : [],
        "messages"        : [],
    }
    t0 = time.time()
    with InvestigationSession(cluster_id=cluster_id):
        result = AML_GRAPH.invoke(initial_state)
    return result, time.time() - t0


# ── GET /health ───────────────────────────────────────────────────────────────
@router.get("/health", response_model=HealthResponse, tags=["System"])
async def health_check():
    """Returns current system status and configuration."""
    agentops_ready = False
    try:
        import agentops
        agentops_ready = True
    except Exception:
        pass

    return HealthResponse(
        status         = "ok",
        groq_model     = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
        risk_threshold = int(os.getenv("RISK_THRESHOLD", "70")),
        alert_email    = os.getenv("ALERT_EMAIL_TO") or None,
        agentops_ready = agentops_ready,
        timestamp      = datetime.utcnow().isoformat(),
    )


# ── GET /clusters ─────────────────────────────────────────────────────────────
@router.get("/clusters", response_model=list[ClusterSummary], tags=["Data"])
async def list_clusters():
    """List all available transaction clusters with summary stats."""
    clusters = get_all_clusters()
    if not clusters:
        raise HTTPException(status_code=404, detail="No transaction data found. Run data/generate_mock_transactions.py first.")
    return clusters


# ── GET /clusters/{cluster_id} ────────────────────────────────────────────────
@router.get("/clusters/{cluster_id}", response_model=TransactionListResponse, tags=["Data"])
async def get_cluster(cluster_id: str):
    """Return all transactions for a specific cluster."""
    txns = get_transactions_by_cluster(cluster_id)
    if not txns:
        raise HTTPException(status_code=404, detail=f"Cluster '{cluster_id}' not found.")
    sus = sum(1 for t in txns if t.get("is_suspicious", False))
    return TransactionListResponse(
        cluster_id   = cluster_id,
        total        = len(txns),
        suspicious   = sus,
        clean        = len(txns) - sus,
        transactions = txns,
    )


# ── POST /investigate ─────────────────────────────────────────────────────────
@router.post("/investigate", response_model=InvestigateResponse, tags=["Investigation"])
async def investigate(req: InvestigateRequest, background_tasks: BackgroundTasks):
    """
    Run the full AML LangGraph investigation on a cluster.

    - Loads transactions from CSV if not provided inline
    - Runs: ingest → pii_guard → graph_analysis → llm_reason → [tool_loop] → SAR/dismiss
    - If escalated AND SMTP is configured: sends HTML alert email to recipient
    - Logs run to MLflow

    The email is sent asynchronously so it doesn't delay the API response.
    """
    cluster_id = req.cluster_id

    # Load transactions
    if req.transactions:
        txns = [t.model_dump() for t in req.transactions]
    else:
        txns = get_transactions_by_cluster(cluster_id)
        if not txns:
            raise HTTPException(
                status_code=404,
                detail=f"No transactions found for cluster '{cluster_id}'. "
                       "Run data/generate_mock_transactions.py first."
            )

    log.info(f"Investigation started | cluster={cluster_id} | txns={len(txns)}")

    try:
        # Run the LangGraph agent (blocking — run in thread pool for FastAPI)
        loop   = asyncio.get_event_loop()
        result, duration = await loop.run_in_executor(
            None, _run_investigation, cluster_id, txns, req.risk_threshold
        )
    except Exception as e:
        log.error(f"Investigation failed: {e}")
        raise HTTPException(status_code=500, detail=f"Investigation error: {str(e)}")

    # Log to MLflow in background
    run_id = None
    try:
        run_id = log_investigation_run(result, duration)
    except Exception as e:
        log.warning(f"MLflow logging failed: {e}")

    # Email alert sending has been disabled here to enforce Human-in-the-Loop.
    # The user must manually review and trigger the alert via /alert/send/manual.
    email_sent  = False
    alert_email = req.alert_email or os.getenv("ALERT_EMAIL_TO")

    return InvestigateResponse(
        cluster_id      = cluster_id,
        decision        = result.get("decision", "unknown"),
        risk_score      = result.get("risk_score", 0),
        reasoning       = result.get("reasoning", ""),
        typology_hints  = result.get("typology_hints", []),
        graph_features  = result.get("graph_features", {}),
        sar_draft       = result.get("sar_draft", ""),
        guard_passed    = result.get("guard_passed", False),
        tool_calls_made = result.get("tool_calls_made", 0),
        audit_log       = result.get("audit_log", []),
        email_sent      = email_sent,
        alert_email     = alert_email if email_sent else None,
        mlflow_run_id   = run_id,
        duration_s      = round(duration, 2),
    )


# ── POST /investigate/batch ───────────────────────────────────────────────────
@router.post("/investigate/batch", tags=["Investigation"])
async def investigate_batch(
    cluster_ids  : list[str],
    risk_threshold: int = Query(70, ge=0, le=100),
    alert_email  : str | None = Query(None),
    background_tasks: BackgroundTasks = BackgroundTasks(),
):
    """
    Run investigations on multiple clusters sequentially.
    Returns a summary list. Emails sent for each escalated cluster.
    """
    if len(cluster_ids) > 6:
        raise HTTPException(status_code=400, detail="Max 6 clusters per batch request.")

    results = []
    for cid in cluster_ids:
        txns = get_transactions_by_cluster(cid)
        if not txns:
            results.append({"cluster_id": cid, "error": "not found"})
            continue
        try:
            loop = asyncio.get_event_loop()
            result, duration = await loop.run_in_executor(
                None, _run_investigation, cid, txns, risk_threshold
            )
            # Email alert sending disabled for batch to enforce Human-in-the-Loop.
            email_sent = False
            recipient  = alert_email or os.getenv("ALERT_EMAIL_TO")

            results.append({
                "cluster_id"  : cid,
                "decision"    : result.get("decision"),
                "risk_score"  : result.get("risk_score"),
                "email_sent"  : email_sent,
                "duration_s"  : round(duration, 2),
            })
        except Exception as e:
            results.append({"cluster_id": cid, "error": str(e)})

    return {"batch_results": results, "total": len(results)}


# ── POST /alert/send/manual ───────────────────────────────────────────────────
@router.post("/alert/send/manual", tags=["Notifications"])
async def send_manual_alert(req: ManualAlertRequest, background_tasks: BackgroundTasks):
    """
    Manually send an AML alert email after human review.
    """
    state_dict = req.investigate_result.model_dump()
    duration = state_dict.pop("duration_s", 0.0)
    to_email = req.to_email or os.getenv("ALERT_EMAIL_TO")
    
    background_tasks.add_task(
        send_alert_email_async,
        state_dict, duration, to_email
    )
    log.info(f"Manual email alert queued → {to_email}")
    return {"status": "queued", "to": to_email}


# ── POST /alert/test ──────────────────────────────────────────────────────────
@router.post("/alert/test", tags=["Notifications"])
async def test_alert_email(to_email: str = Query(..., description="Recipient email to test")):
    """
    Send a test AML alert email with synthetic data to verify SMTP config.
    Useful for confirming email credentials before running real investigations.
    """
    mock_state: dict[str, Any] = {
        "cluster_id"      : "TEST-CLUSTER",
        "risk_score"      : 88,
        "reasoning"       : "TEST ALERT — This is a synthetic investigation result "
                            "generated to verify email alert configuration.",
        "typology_hints"  : ["structuring", "layering"],
        "graph_features"  : {
            "node_count": 7, "edge_count": 11, "has_cycles": True,
            "total_volume_usd": 46500, "transactions_below_10k": 5,
            "structuring_ratio": 0.71,
        },
        "sar_draft"       : "SUSPICIOUS ACTIVITY REPORT — TEST DRAFT\n====\nThis is a test SAR draft.",
        "audit_log"       : [
            "[09:00:00] ingest_node | cluster=TEST-CLUSTER | txns=11",
            "[09:00:01] pii_guard_node | masked 7 identifiers",
            "[09:00:02] graph_analysis_node | nodes=7 | hints=3",
            "[09:00:05] llm_reason_node | risk=88 | typology=smurfing",
            "[09:00:06] sar_generator_node | SAR draft generated",
        ],
        "masked_transactions": [],
        "decision"        : "escalate",
        "tool_calls_made" : 1,
    }
    sent = await send_alert_email_async(mock_state, duration=5.2, to_email=to_email)
    if sent:
        return {"status": "sent", "to": to_email}
    else:
        raise HTTPException(
            status_code=500,
            detail="Email send failed. Check SMTP credentials in .env file. "
                   "For Gmail: use an App Password (not your account password)."
        )


# ── POST /alert/config ────────────────────────────────────────────────────────
@router.post("/alert/config", tags=["Notifications"])
async def update_alert_config(req: AlertConfigRequest):
    """
    Update SMTP / alert email configuration at runtime without restart.
    Overwrites the corresponding environment variables in the running process.
    (For production: use a secrets manager instead.)
    """
    os.environ["ALERT_EMAIL_TO"]   = req.email
    os.environ["SMTP_HOST"]        = req.smtp_host
    os.environ["SMTP_PORT"]        = str(req.smtp_port)
    os.environ["SMTP_USER"]        = req.smtp_user
    os.environ["SMTP_PASSWORD"]    = req.smtp_password
    os.environ["EMAIL_FROM_NAME"]  = req.from_name
    log.info(f"Alert config updated | recipient={req.email}")
    return {"status": "updated", "alert_email": req.email}


# ── GET /transactions/csv ─────────────────────────────────────────────────────
@router.get("/transactions/csv", tags=["Data"])
async def download_csv():
    """Download the full transaction CSV file for local inspection."""
    if not CSV_PATH.exists():
        raise HTTPException(status_code=404, detail="CSV not generated yet. POST /transactions/generate first.")
    return FileResponse(str(CSV_PATH), media_type="text/csv", filename="aml_transactions.csv")


# ── POST /transactions/generate ───────────────────────────────────────────────
@router.post("/transactions/generate", tags=["Data"])
async def generate_transactions():
    """Re-generate the mock transaction dataset (106 records across 6 clusters)."""
    from data.generate_mock_transactions import run
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, run)
    clusters = get_all_clusters()
    return {
        "status"  : "generated",
        "total"   : sum(c["total"] for c in clusters),
        "clusters": clusters,
    }

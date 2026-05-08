"""
api/schemas.py — Pydantic request/response models for the FastAPI layer.
"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field, EmailStr


# ── Request models ────────────────────────────────────────────────────────────

class TransactionIn(BaseModel):
    txn_id       : str
    timestamp    : str
    from_account : str
    to_account   : str
    from_bank    : str = ""
    to_bank      : str = ""
    amount_usd   : float
    channel      : str
    cluster_id   : str
    pattern      : str = ""
    is_suspicious: bool = False
    risk_label   : str = "UNKNOWN"

    model_config = {"json_schema_extra": {"example": {
        "txn_id": "abc-123", "timestamp": "2024-11-01T09:00:00",
        "from_account": "ACCT-001", "to_account": "ACCT-002",
        "amount_usd": 9800.0, "channel": "WIRE",
        "cluster_id": "CLUSTER_A", "is_suspicious": True, "risk_label": "HIGH",
    }}}


class InvestigateRequest(BaseModel):
    cluster_id       : str  = Field(..., description="Cluster ID to investigate")
    risk_threshold   : int  = Field(70, ge=0, le=100, description="Escalation threshold")
    alert_email      : Optional[str] = Field(None, description="Override alert recipient email")
    transactions     : Optional[list[TransactionIn]] = Field(
        None, description="Inline transactions (omit to load from CSV by cluster_id)")

    model_config = {"json_schema_extra": {"example": {
        "cluster_id": "CLUSTER_A",
        "risk_threshold": 70,
        "alert_email": "investigator@bank.com",
    }}}


class AlertConfigRequest(BaseModel):
    email        : str  = Field(..., description="Recipient email for AML alerts")
    smtp_host    : str  = Field("smtp.gmail.com")
    smtp_port    : int  = Field(587)
    smtp_user    : str  = Field(...)
    smtp_password: str  = Field(...)
# ── Response models ───────────────────────────────────────────────────────────

class GraphFeaturesOut(BaseModel):
    node_count                 : int
    edge_count                 : int
    has_cycles                 : bool
    total_volume_usd           : float
    transactions_below_10k     : int
    structuring_ratio          : float
    top_centrality_score       : float
    weakly_connected_components: int
    unique_channels            : int
    avg_amount_usd             : float


class InvestigateResponse(BaseModel):
    cluster_id      : str
    decision        : str           # "escalate" | "dismiss"
    risk_score      : float
    reasoning       : str
    typology_hints  : list[str]
    graph_features  : dict[str, Any]
    sar_draft       : str
    guard_passed    : bool
    tool_calls_made : int
    audit_log       : list[str]
    email_sent      : bool
    alert_email     : Optional[str]
    mlflow_run_id   : Optional[str]
    duration_s      : float
    created_at      : str = Field(default_factory=lambda: datetime.utcnow().isoformat())


class ManualAlertRequest(BaseModel):
    investigate_result: InvestigateResponse
    to_email: Optional[str] = None


class TransactionListResponse(BaseModel):
    cluster_id   : str
    total        : int
    suspicious   : int
    clean        : int
    transactions : list[dict]


class ClusterSummary(BaseModel):
    cluster_id   : str
    total        : int
    suspicious   : int
    risk_label   : str
    patterns     : list[str]


class HealthResponse(BaseModel):
    status       : str
    groq_model   : str
    risk_threshold: int
    alert_email  : Optional[str]
    agentops_ready: bool
    timestamp    : str

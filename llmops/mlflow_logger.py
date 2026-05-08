"""
llmops/mlflow_logger.py — MLflow experiment tracking.

WHY MLFLOW:
  MLflow tracks every investigation run as an experiment "run", logging:
    - Input parameters (cluster_id, risk_threshold, model name)
    - Output metrics (risk_score, tool_calls_made, sar_length)
    - Artifacts (SAR draft text, audit log, graph features JSON)
    - Tags (decision: escalate/dismiss, typology)

  This lets you compare runs over time, tune the risk threshold,
  and demonstrate reproducibility for compliance audits.

  MLflow runs locally — no cloud account needed.
  Start UI with: mlflow ui --port 5000
"""
from __future__ import annotations
import json, logging, os
from datetime import datetime
from typing import Any

log = logging.getLogger(__name__)


def log_investigation_run(
    state: dict[str, Any],
    run_duration_s: float = 0.0,
) -> str | None:
    """
    Log a completed AML investigation run to MLflow.

    Args:
        state: Final AMLState dict after graph execution
        run_duration_s: Wall-clock time for the full run

    Returns:
        MLflow run_id string, or None if MLflow unavailable
    """
    try:
        import mlflow

        mlflow.set_tracking_uri(os.getenv("MLFLOW_TRACKING_URI", "http://localhost:5000"))
        mlflow.set_experiment(os.getenv("MLFLOW_EXPERIMENT_NAME", "aml-poc"))

        with mlflow.start_run(run_name=f"aml-{state.get('cluster_id','UNK')}-{datetime.utcnow():%H%M%S}") as run:

            # Parameters (inputs / config)
            mlflow.log_params({
                "cluster_id"      : state.get("cluster_id", "UNKNOWN"),
                "model"           : os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
                "risk_threshold"  : os.getenv("RISK_THRESHOLD", "70"),
                "max_tool_iters"  : os.getenv("MAX_TOOL_ITERATIONS", "3"),
                "raw_txn_count"   : len(state.get("raw_transactions", [])),
            })

            # Metrics (outputs)
            mlflow.log_metrics({
                "risk_score"      : float(state.get("risk_score", 0)),
                "tool_calls_made" : float(state.get("tool_calls_made", 0)),
                "sar_length_chars": float(len(state.get("sar_draft", ""))),
                "run_duration_s"  : run_duration_s,
                "nodes_visited"   : float(len(state.get("audit_log", []))),
            })

            # Tags
            mlflow.set_tags({
                "decision"        : state.get("decision", "unknown"),
                "typology"        : _extract_typology(state.get("reasoning", "")),
                "guard_passed"    : str(state.get("guard_passed", False)),
                "pii_tokens_count": str(len(state.get("pii_map", {}))),
            })

            # Artifacts
            _log_artifact(run.info.run_id, "sar_draft.txt",
                          state.get("sar_draft", "(no SAR generated)"))
            _log_artifact(run.info.run_id, "audit_log.txt",
                          "\n".join(state.get("audit_log", [])))
            _log_artifact(run.info.run_id, "graph_features.json",
                          json.dumps(state.get("graph_features", {}), indent=2))

            log.info(f"MLflow run logged | run_id={run.info.run_id} | "
                     f"decision={state.get('decision')}")
            return run.info.run_id

    except ImportError:
        log.warning("mlflow not installed — pip install mlflow")
    except Exception as e:
        log.warning(f"MLflow logging failed: {e}")
    return None


def _log_artifact(run_id: str, filename: str, content: str) -> None:
    """Write content to a temp file and log as MLflow artifact."""
    import mlflow, tempfile, pathlib
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=f"_{filename}",
                                     delete=False) as f:
        f.write(content)
        tmp = f.name
    mlflow.log_artifact(tmp, artifact_path="investigation")
    pathlib.Path(tmp).unlink(missing_ok=True)


def _extract_typology(reasoning: str) -> str:
    for keyword in ["structuring", "smurfing", "layering", "shell", "rapid movement"]:
        if keyword in reasoning.lower():
            return keyword
    return "unknown"

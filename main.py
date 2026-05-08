"""
main.py — CLI entrypoint for headless / CI runs.

Usage:
    python main.py --cluster CLUSTER_A
    python main.py --cluster CLUSTER_B --threshold 60

Runs the full LangGraph AML agent, prints results to stdout,
and logs everything to AgentOps + MLflow.
"""
from __future__ import annotations
import argparse, json, logging, os, sys, time
from dotenv import load_dotenv
from llmops.logging_setup import configure_logging

load_dotenv()
configure_logging()
log = logging.getLogger("main")


def main():
    parser = argparse.ArgumentParser(description="AML Investigator POC — CLI")
    parser.add_argument("--cluster",   default="CLUSTER_A",
                        choices=["CLUSTER_A", "CLUSTER_B"])
    parser.add_argument("--threshold", type=int, default=70,
                        help="Risk score threshold for escalation (default 70)")
    args = parser.parse_args()

    os.environ["RISK_THRESHOLD"] = str(args.threshold)

    # Generate mock data if needed
    csv_path = "data/transactions.csv"
    if not os.path.exists(csv_path):
        log.info("Generating mock transaction data...")
        from data.generate_mock_transactions import run as gen
        gen()

    # Load cluster
    import pandas as pd
    df   = pd.read_csv(csv_path)
    txns = df[df["cluster_id"] == args.cluster].to_dict("records")
    log.info(f"Loaded {len(txns)} transactions for {args.cluster}")

    # Init AgentOps
    from llmops.tracer import init_agentops, InvestigationSession
    from llmops.mlflow_logger import log_investigation_run
    init_agentops()

    # Run graph
    from agent.graph import AML_GRAPH
    initial_state = {
        "raw_transactions": txns,
        "cluster_id"      : args.cluster,
        "audit_log"       : [],
        "messages"        : [],
    }

    log.info("Starting LangGraph AML investigation...")
    start = time.time()

    with InvestigationSession(cluster_id=args.cluster):
        result = AML_GRAPH.invoke(initial_state)

    elapsed = time.time() - start

    # Print summary
    print("\n" + "="*60)
    print(f"  AML INVESTIGATION RESULT — {args.cluster}")
    print("="*60)
    print(f"  Decision   : {result.get('decision','?').upper()}")
    print(f"  Risk Score : {result.get('risk_score', 0):.1f} / 100")
    print(f"  Typology   : extracted from reasoning")
    print(f"  Tool Calls : {result.get('tool_calls_made', 0)}")
    print(f"  Duration   : {elapsed:.2f}s")
    print(f"  Guard Pass : {result.get('guard_passed', False)}")
    print("-"*60)
    print("AUDIT TRAIL:")
    for entry in result.get("audit_log", []):
        print(f"  {entry}")
    if result.get("sar_draft"):
        print("\nSAR DRAFT PREVIEW (first 500 chars):")
        print(result["sar_draft"][:500])
    print("="*60)

    # Log to MLflow
    run_id = log_investigation_run(result, elapsed)
    if run_id:
        log.info(f"MLflow run_id: {run_id} — view at http://localhost:5000")


if __name__ == "__main__":
    main()

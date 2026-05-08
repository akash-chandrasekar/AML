"""
llmops/tracer.py — AgentOps + Langfuse tracing setup.

WHY AGENTOPS (AgentSpan framework):
  AgentOps is the chosen AgentSpan framework for this POC.
  It provides:
    - Session-level tracing (one session per investigation run)
    - Automatic LLM call spans (model, tokens, latency, cost estimate)
    - Tool call child spans (tool name, args, result, duration)
    - Agent action spans for each LangGraph node
    - Free dashboard at app.agentops.ai

HOW IT WORKS:
  1. agentops.init() patched once at startup — hooks into LangChain callbacks
  2. agentops.start_session() called per investigation (InvestigationSession ctx mgr)
  3. Every ChatGroq call is intercepted automatically — no manual instrumentation
  4. agentops.end_session() closes the trace with pass/fail status

LANGFUSE (secondary LLMOps layer):
  Langfuse provides prompt-level tracing and evaluation scoring
  alongside AgentOps. Both run simultaneously via LangChain callbacks.
"""
from __future__ import annotations
import logging, os

log = logging.getLogger(__name__)
_agentops_ready = False


def init_agentops() -> None:
    """Initialise AgentOps SDK once at application startup."""
    global _agentops_ready
    if _agentops_ready:
        return
    api_key = os.getenv("AGENTOPS_API_KEY", "")
    if not api_key:
        log.warning("AGENTOPS_API_KEY not set — AgentOps tracing disabled")
        return
    try:
        import agentops
        logging.getLogger("agentops").setLevel(logging.WARNING)
        logging.getLogger("agentops.client").setLevel(logging.WARNING)
        logging.getLogger("agentops.client.api").setLevel(logging.WARNING)
        logging.getLogger("agentops.client.api.versions.v3").setLevel(logging.WARNING)
        agentops.init(api_key=api_key, auto_start_session=False)
        _agentops_ready = True
        log.info("AgentOps initialised — https://app.agentops.ai")
    except ImportError:
        log.warning("agentops not installed — pip install agentops")


class InvestigationSession:
    """
    Context manager wrapping one end-to-end AML investigation run.

    Usage:
        with InvestigationSession(cluster_id="CLUSTER_A"):
            result = AML_GRAPH.invoke(initial_state)

    AgentOps records everything inside the with-block as a single session:
    LLM calls, tool spans, node actions, token counts, latency, cost estimate.
    """
    def __init__(self, cluster_id: str, tags: list[str] | None = None):
        self.cluster_id = cluster_id
        self.tags       = tags or ["aml", "poc", cluster_id]
        self._session   = None

    def __enter__(self):
        if _agentops_ready:
            try:
                import agentops
                self._session = agentops.start_session(tags=self.tags)
                log.info(f"AgentOps session started | cluster={self.cluster_id}")
            except Exception as e:
                log.warning(f"AgentOps session start failed: {e}")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self._session:
            try:
                import agentops
                agentops.end_session("Fail" if exc_type else "Success")
                log.info("AgentOps session ended")
            except Exception as e:
                log.warning(f"AgentOps session end failed: {e}")
        return False


def get_langfuse_callback():
    """
    Returns a Langfuse CallbackHandler for LangChain prompt tracing.
    Attach via: llm.invoke(msgs, config={"callbacks": [get_langfuse_callback()]})
    Free tier: 50,000 observations/month at cloud.langfuse.com
    """
    try:
        from langfuse.callback import CallbackHandler
        return CallbackHandler(
            secret_key=os.getenv("LANGFUSE_SECRET_KEY", ""),
            public_key=os.getenv("LANGFUSE_PUBLIC_KEY", ""),
            host=os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com"),
        )
    except Exception as e:
        log.warning(f"Langfuse callback unavailable: {e}")
        return None

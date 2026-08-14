from __future__ import annotations

import asyncio
import json
import logging
from functools import partial
from typing import Any

from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langchain_groq import ChatGroq

from app.agent.state import AgentState
from app.config import GROQ_API_KEY, qdrant_client
from app.services.retrieval import retrieve_context
from app.services.tools import AVAILABLE_TOOLS

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module-level ChatGroq singleton — created once, reused across all requests.
# ChatGroq is stateless and thread-safe; instantiating it per-request wastes
# time on repeated HTTP client setup and object allocation.
# ---------------------------------------------------------------------------
_llm_base = ChatGroq(
    model="llama-3.3-70b-versatile",
    api_key=GROQ_API_KEY,
    max_tokens=500,
)

# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------
# Build once at import time.  Each entry pairs a LangChain StructuredTool
# (used by ChatGroq.bind_tools for schema negotiation) with the original
# async handler (used by execute_tools_node for actual execution, where we
# must inject tenant_id before calling).
# ---------------------------------------------------------------------------

def _build_tool_registry() -> dict[str, dict[str, Any]]:
    """
    Convert every entry in AVAILABLE_TOOLS into a LangChain StructuredTool
    so the model can reason about them via bind_tools(), while keeping the
    original async handler accessible for safe, tenant-scoped execution.
    """
    registry: dict[str, dict[str, Any]] = {}

    for name, entry in AVAILABLE_TOOLS.items():
        fn_def = entry["schema"]["function"]
        handler = entry["handler"]

        # Build a synchronous no-op stub whose signature matches the tool's
        # JSON schema.  ChatGroq only uses the schema for function-calling
        # negotiation; the real async handler is invoked separately in
        # execute_tools_node with tenant_id already injected.
        def _make_stub(h=handler):
            def stub(**kwargs: Any) -> str:  # pragma: no cover
                # This path is never reached; execution goes through the
                # async handler in execute_tools_node.
                raise NotImplementedError("Use execute_tools_node for execution.")
            return stub

        lc_tool = StructuredTool.from_function(
            func=_make_stub(),
            name=fn_def["name"],
            description=fn_def["description"],
            args_schema=None,          # LangChain infers from the func signature;
                                       # the model sees the Groq schema via bind_tools.
            return_direct=False,
        )

        registry[name] = {
            "lc_tool": lc_tool,
            "handler": handler,
        }

    return registry


_TOOL_REGISTRY: dict[str, dict[str, Any]] = _build_tool_registry()


def get_tool_registry() -> dict[str, dict[str, Any]]:
    """Return the global tool registry (built once at module load)."""
    return _TOOL_REGISTRY


# ---------------------------------------------------------------------------
# Node: retrieve_context_node
# ---------------------------------------------------------------------------

async def retrieve_context_node(state: AgentState) -> dict[str, Any]:
    """
    Pull the latest user message and query Qdrant for relevant KB chunks,
    scoped strictly to the current tenant.

    Returns a partial state update with ``retrieved_docs`` populated.
    """
    messages = state["messages"]
    tenant_id = state["tenant_id"]

    # Find the most recent human message to use as the retrieval query.
    query = ""
    for msg in reversed(messages):
        role = getattr(msg, "type", None) or getattr(msg, "role", None)
        if role in ("human", "user"):
            query = msg.content if hasattr(msg, "content") else str(msg)
            break

    if not query:
        logger.warning("retrieve_context_node: no user message found in state, skipping retrieval.")
        return {"retrieved_docs": []}

    # retrieve_context is synchronous (Qdrant sync client). Run it in the
    # default thread-pool executor so it never blocks the event loop.
    loop = asyncio.get_running_loop()
    raw: str = await loop.run_in_executor(
        None, partial(retrieve_context, query, tenant_id, qdrant_client)
    )
    chunks = [chunk.strip() for chunk in raw.split("\n\n") if chunk.strip()]

    logger.debug(
        "retrieve_context_node: retrieved %d chunks for tenant '%s'.",
        len(chunks),
        tenant_id,
    )

    return {"retrieved_docs": chunks}


# ---------------------------------------------------------------------------
# Node: call_model_node
# ---------------------------------------------------------------------------

async def call_model_node(state: AgentState) -> dict[str, Any]:
    """
    Resolve which tools this tenant may use, build the grounded system
    message, and invoke the Groq LLM asynchronously.

    Returns a partial state update with the new ``AIMessage`` appended to
    ``messages``.
    """
    tenant_id = state["tenant_id"]
    system_prompt = state["system_prompt"]
    allowed_tools = state.get("allowed_tools", [])
    retrieved_docs = state.get("retrieved_docs", [])

    # ------------------------------------------------------------------
    # Capability resolution: only expose tools the tenant is allowed to use
    # ------------------------------------------------------------------
    registry = get_tool_registry()
    tenant_lc_tools = [
        registry[name]["lc_tool"]
        for name in allowed_tools
        if name in registry
    ]

    # ------------------------------------------------------------------
    # Build the grounded system message
    # ------------------------------------------------------------------
    context_block = ""
    if retrieved_docs:
        context_block = (
            "\n\n---\nRelevant context from the knowledge base:\n\n"
            + "\n\n".join(retrieved_docs)
            + "\n---"
        )

    tool_hint = (
        "\n\nIf a tool is available and relevant to the question, use it. "
        "Otherwise answer directly from the context above."
        if tenant_lc_tools
        else ""
    )

    full_system_content = f"{system_prompt}{context_block}{tool_hint}"

    # ------------------------------------------------------------------
    # Assemble message list: system message prepended, then conversation
    # ------------------------------------------------------------------
    messages_to_send = [SystemMessage(content=full_system_content)] + list(state["messages"])

    # ------------------------------------------------------------------
    # Bind permitted tools to the module-level singleton (bind_tools returns
    # a new runnable and does not mutate _llm_base, so this is safe).
    # ------------------------------------------------------------------
    llm = _llm_base.bind_tools(tenant_lc_tools) if tenant_lc_tools else _llm_base

    logger.debug(
        "call_model_node: invoking model for tenant '%s' with %d tool(s).",
        tenant_id,
        len(tenant_lc_tools),
    )

    response: AIMessage = await llm.ainvoke(messages_to_send)

    return {"messages": [response]}


# ---------------------------------------------------------------------------
# Node: execute_tools_node
# ---------------------------------------------------------------------------

async def execute_tools_node(state: AgentState) -> dict[str, Any]:
    """
    Execute every tool call requested in the last AI message.

    Security invariant
    ------------------
    ``tenant_id`` is *always* injected into tool arguments here, server-side,
    regardless of what the model sent.  This prevents IDOR attacks where a
    compromised prompt might supply a different tenant's ID.

    Returns a partial state update with ``ToolMessage`` results appended to
    ``messages`` and an incremented ``tool_calls_count``.
    """
    registry = get_tool_registry()
    allowed_tools = state.get("allowed_tools", [])
    tenant_id = state["tenant_id"]

    # The last message must be the AI's response containing tool calls.
    last_message: AIMessage = state["messages"][-1]
    tool_calls = getattr(last_message, "tool_calls", None) or []

    if not tool_calls:
        logger.debug("execute_tools_node: no tool calls in last message.")
        return {"tool_calls_count": state.get("tool_calls_count", 0)}

    result_messages: list[ToolMessage] = []
    calls_made = 0

    for tool_call in tool_calls:
        # tool_call is a dict: {"id": ..., "name": ..., "args": {...}}
        tool_name: str = tool_call["name"]
        tool_call_id: str = tool_call["id"]
        tool_args: dict[str, Any] = dict(tool_call.get("args", {}))

        # ------------------------------------------------------------------
        # Double-gate: must be in global registry AND tenant's allowed list
        # ------------------------------------------------------------------
        if tool_name not in registry:
            logger.warning(
                "execute_tools_node: tool '%s' is not in the global registry — skipping.",
                tool_name,
            )
            result_messages.append(
                ToolMessage(
                    tool_call_id=tool_call_id,
                    content=json.dumps({"error": f"Unknown tool: {tool_name}"}),
                )
            )
            continue

        if tool_name not in allowed_tools:
            logger.warning(
                "execute_tools_node: tool '%s' is not permitted for tenant '%s' — skipping.",
                tool_name,
                tenant_id,
            )
            result_messages.append(
                ToolMessage(
                    tool_call_id=tool_call_id,
                    content=json.dumps(
                        {"error": f"Tool '{tool_name}' is not permitted for this tenant."}
                    ),
                )
            )
            continue

        # ------------------------------------------------------------------
        # Inject tenant_id — server-enforced, cannot be overridden by model
        # ------------------------------------------------------------------
        tool_args["tenant_id"] = tenant_id

        # ------------------------------------------------------------------
        # Execute
        # ------------------------------------------------------------------
        handler = registry[tool_name]["handler"]
        try:
            tool_result = await handler(**tool_args)
        except Exception as exc:
            logger.exception(
                "execute_tools_node: tool '%s' raised an exception for tenant '%s'.",
                tool_name,
                tenant_id,
            )
            tool_result = {"error": f"Tool execution failed: {exc}"}

        result_messages.append(
            ToolMessage(
                tool_call_id=tool_call_id,
                content=json.dumps(tool_result),
            )
        )
        calls_made += 1

        logger.debug(
            "execute_tools_node: executed tool '%s' for tenant '%s'.",
            tool_name,
            tenant_id,
        )

    return {
        "messages": result_messages,
        "tool_calls_count": state.get("tool_calls_count", 0) + calls_made,
    }

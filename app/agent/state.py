from __future__ import annotations

from typing import Annotated, List, Optional
from typing_extensions import TypedDict

from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    """
    Shared state that flows through every node in the NexusDesk agent graph.

    Fields
    ------
    messages
        Full conversation history.  The ``add_messages`` reducer appends
        new messages rather than replacing the list on every state update.
    tenant_id
        Immutable tenant identifier injected at graph entry.  Propagated
        into every tool call to enforce strict tenant isolation.
    system_prompt
        Tenant-specific system instructions loaded before the first LLM
        call.
    allowed_tools
        List of tool names this tenant is permitted to use.  Used by both
        ``call_model_node`` (capability resolution) and
        ``execute_tools_node`` (execution guard).
    retrieved_docs
        Chunks returned by the vector-retrieval step.  Injected into the
        system message so the model has grounded context.
    tool_calls_count
        Running total of tool executions in the current turn.  The router
        enforces a hard cap of 3 to prevent runaway loops.
    confidence
        Optional confidence score (0–100) produced by the model.  Stored
        here so downstream consumers (e.g. escalation logic) can read it
        from the final state.
    escalation_triggered
        Set to ``True`` when confidence falls below the configured
        threshold, signalling that the conversation should be handed off
        for human review.
    """

    messages: Annotated[list, add_messages]
    tenant_id: str
    system_prompt: str
    allowed_tools: List[str]
    retrieved_docs: List[str]
    tool_calls_count: int
    confidence: Optional[float]
    escalation_triggered: bool

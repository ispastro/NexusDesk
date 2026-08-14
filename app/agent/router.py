from __future__ import annotations

import logging
from typing import Literal

from langchain_core.messages import AIMessage
from langgraph.graph import END

from app.agent.state import AgentState

logger = logging.getLogger(__name__)

# Hard cap: maximum number of tool-execution rounds per turn.
# Prevents infinite tool-call loops regardless of model behaviour.
MAX_TOOL_CALLS = 3


def should_continue(state: AgentState) -> Literal["tools", "__end__"]:
    """
    Two-layer routing decision after every ``call_model_node`` execution.

    Layer 1 — Intent check
        If the model did not request any tool calls, the turn is complete.
        Route to ``END``.

    Layer 2 — Application-level tool cap
        If the accumulated ``tool_calls_count`` has already reached
        ``MAX_TOOL_CALLS`` (3), force the graph to exit regardless of what
        the model requested.  This is a hard safety guard against runaway
        agentic loops that could exhaust API quota or cause latency spikes.

    Otherwise
        Route to ``"tools"`` to execute the pending tool calls, then loop
        back to ``"agent"``.

    Parameters
    ----------
    state:
        Current graph state after the latest model invocation.

    Returns
    -------
    ``"tools"`` or ``END`` (``"__end__"``).
    """
    last_message: AIMessage = state["messages"][-1]
    tool_calls = getattr(last_message, "tool_calls", None) or []

    # Layer 1: model chose not to call any tool → we are done.
    if not tool_calls:
        logger.debug("should_continue: no tool calls requested — routing to END.")
        return END

    # Layer 2: hard cap on tool rounds to prevent infinite loops.
    current_count = state.get("tool_calls_count", 0)
    if current_count >= MAX_TOOL_CALLS:
        logger.warning(
            "should_continue: tool_calls_count=%d reached cap of %d — "
            "forcing END to prevent runaway loop.",
            current_count,
            MAX_TOOL_CALLS,
        )
        return END

    logger.debug(
        "should_continue: %d tool call(s) pending (count so far: %d/%d) — routing to tools.",
        len(tool_calls),
        current_count,
        MAX_TOOL_CALLS,
    )
    return "tools"

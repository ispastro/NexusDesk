from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agent.nodes import call_model_node, execute_tools_node, retrieve_context_node
from app.agent.router import should_continue
from app.agent.state import AgentState

# ---------------------------------------------------------------------------
# Graph assembly
# ---------------------------------------------------------------------------

_builder = StateGraph(AgentState)

# --- Nodes ------------------------------------------------------------------
_builder.add_node("retrieve_context", retrieve_context_node)
_builder.add_node("agent", call_model_node)
_builder.add_node("tools", execute_tools_node)

# --- Edges ------------------------------------------------------------------
# Entry point: always retrieve KB context before the first model call.
_builder.add_edge(START, "retrieve_context")
_builder.add_edge("retrieve_context", "agent")

# After the model responds, the router decides whether to execute tools or stop.
_builder.add_conditional_edges(
    "agent",
    should_continue,
    {
        "tools": "tools",
        END: END,
    },
)

# After tool execution, always loop back to the model so it can incorporate
# the tool results into its next response.
_builder.add_edge("tools", "agent")

# ---------------------------------------------------------------------------
# Compiled graph — import this instance from other modules
# ---------------------------------------------------------------------------
nexus_graph = _builder.compile()

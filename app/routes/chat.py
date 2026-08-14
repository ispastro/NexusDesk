import asyncio
import json

from fastapi import APIRouter, Header, HTTPException
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from app.agent.graph import nexus_graph
from app.config import CONFIDENCE_THRESHOLD, groq_client, redis_client
from app.services.auth import resolve_tenant_from_api_key
from app.services.escalations import log_escalation
from app.services.memory import get_history, save_history
from app.services.tenants import get_tenant_config

router = APIRouter()


class ChatRequest(BaseModel):
    session_id: str
    message: str


def _history_to_lc_messages(history: list[dict]) -> list:
    """
    Convert the Redis-persisted history (list of {"role": ..., "content": ...}
    dicts) into LangChain message objects that the graph state expects.
    """
    from langchain_core.messages import AIMessage, HumanMessage

    mapping = {"user": HumanMessage, "assistant": AIMessage}
    messages = []
    for entry in history:
        cls = mapping.get(entry["role"])
        if cls:
            messages.append(cls(content=entry["content"]))
    return messages


def _build_scoring_messages(answer: str, tool_was_used: bool) -> list[dict]:
    tool_hint = (
        "A tool was already called and returned real, authoritative data. "
        "If the answer is based on that tool result, confidence should be 80-100.\n\n"
        if tool_was_used
        else ""
    )
    return [
        {
            "role": "system",
            "content": (
                "You are a confidence-scoring assistant. "
                "Given the answer below, respond ONLY with valid JSON in this exact format:\n"
                '{"confidence": <0-100 integer>, "reasoning": "brief explanation"}\n\n'
                + tool_hint
                + "Confidence guidance:\n"
                "- 80-100: answer directly and completely addresses the question\n"
                "- 40-79: partial information, or requires some inference\n"
                "- 0-39: no relevant information, or answer is a refusal"
            ),
        },
        {"role": "user", "content": f"Answer to score:\n{answer}"},
    ]


def _sync_score(answer: str, tool_was_used: bool) -> tuple[int, str]:
    """Blocking Groq call — runs in a thread via run_in_executor."""
    try:
        response = groq_client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            max_tokens=100,
            messages=_build_scoring_messages(answer, tool_was_used),
            response_format={"type": "json_object"},
        )
        parsed = json.loads(response.choices[0].message.content)
        return int(parsed.get("confidence", 0)), parsed.get("reasoning", "")
    except Exception:
        return 0, "Failed to score confidence"


async def _score_confidence(answer: str, tool_was_used: bool) -> tuple[int, str]:
    """
    Post-graph confidence scoring pass.

    The raw Groq client is synchronous.  Running it directly in the async
    handler would block the entire event loop for the duration of the
    network call.  We offload it to the default thread-pool executor so
    FastAPI can continue serving other requests while we wait.
    """
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _sync_score, answer, tool_was_used)


@router.post("/chat")
async def chat(request: ChatRequest, x_api_key: str = Header(...)):
    # ------------------------------------------------------------------
    # Auth & tenant config
    # ------------------------------------------------------------------
    tenant_id = await resolve_tenant_from_api_key(x_api_key)
    if tenant_id is None:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")

    tenant_config = await get_tenant_config(tenant_id, redis_client)
    if tenant_config is None:
        raise HTTPException(status_code=404, detail=f"Unknown tenant: {tenant_id}")

    # ------------------------------------------------------------------
    # Load conversation history and convert to LangChain messages
    # ------------------------------------------------------------------
    history = get_history(request.session_id, redis_client)
    prior_messages = _history_to_lc_messages(history)

    # ------------------------------------------------------------------
    # Build initial graph state and invoke the graph
    # ------------------------------------------------------------------
    initial_state = {
        "messages": prior_messages + [HumanMessage(content=request.message)],
        "tenant_id": tenant_id,
        "system_prompt": tenant_config["system_prompt"],
        "allowed_tools": tenant_config.get("allowed_tools", []),
        "retrieved_docs": [],
        "tool_calls_count": 0,
        "confidence": None,
        "escalation_triggered": False,
    }

    final_state = await nexus_graph.ainvoke(initial_state)

    # ------------------------------------------------------------------
    # Extract the final answer from the last AI message
    # ------------------------------------------------------------------
    answer = ""
    for msg in reversed(final_state["messages"]):
        # Skip tool messages — we want the last AIMessage content
        if getattr(msg, "type", None) == "ai":
            answer = msg.content or ""
            break

    # ------------------------------------------------------------------
    # Confidence scoring (post-graph, non-blocking for the main response)
    # ------------------------------------------------------------------
    tool_was_used = final_state.get("tool_calls_count", 0) > 0
    confidence, reasoning = await _score_confidence(answer, tool_was_used)

    # ------------------------------------------------------------------
    # Escalation: fire-and-forget if below threshold
    # ------------------------------------------------------------------
    escalated = confidence < CONFIDENCE_THRESHOLD
    if escalated:
        asyncio.create_task(
            log_escalation(
                tenant_id,
                request.session_id,
                request.message,
                confidence,
                reasoning,
            )
        )

    # ------------------------------------------------------------------
    # Persist updated conversation history to Redis
    # ------------------------------------------------------------------
    history.append({"role": "user", "content": request.message})
    history.append({"role": "assistant", "content": answer})
    save_history(request.session_id, history, redis_client)

    return {
        "session_id": request.session_id,
        "reply": answer,
        "confidence": confidence,
        "escalated": escalated,
        "reasoning": reasoning,
    }

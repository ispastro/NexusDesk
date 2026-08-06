import json
import asyncio
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel

from app.config import groq_client, qdrant_client, redis_client, CONFIDENCE_THRESHOLD
from app.services.auth import resolve_tenant_from_api_key
from app.services.tenants import get_tenant_config
from app.services.memory import get_history, save_history
from app.services.retrieval import retrieve_context
from app.services.tools import AVAILABLE_TOOLS
from app.services.escalations import log_escalation

router = APIRouter()


class ChatRequest(BaseModel):
    session_id: str
    message: str


@router.post("/chat")
async def chat(request: ChatRequest, x_api_key: str = Header(...)):
    tenant_id = await resolve_tenant_from_api_key(x_api_key)
    if tenant_id is None:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")

    tenant_config = await get_tenant_config(tenant_id, redis_client)
    if tenant_config is None:
        return {"error": f"Unknown tenant: {tenant_id}"}

    retrieved_context = retrieve_context(request.message, tenant_id, qdrant_client)
    history = get_history(request.session_id, redis_client)

    allowed_tool_names = tenant_config.get("allowed_tools", [])
    tenant_tools = [
        AVAILABLE_TOOLS[name]["schema"]
        for name in allowed_tool_names
        if name in AVAILABLE_TOOLS
    ]

    base_system_prompt = {
        "role": "system",
        "content": (
            f"{tenant_config['system_prompt']}\n\n"
            f"Context:\n{retrieved_context}\n\n"
            "If a tool is available and relevant to the question, use it. "
            "Otherwise answer directly from the context."
        )
    }

    messages_to_send = [base_system_prompt] + history + [{"role": "user", "content": request.message}]

    first_response = groq_client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        max_tokens=500,
        messages=messages_to_send,
        tools=tenant_tools if tenant_tools else None,
    )

    first_message = first_response.choices[0].message
    tool_calls = getattr(first_message, "tool_calls", None)

    if tool_calls:
        messages_to_send.append({
            "role": "assistant",
            "content": first_message.content or "",
            "tool_calls": [tc.model_dump() for tc in tool_calls]
        })

        for tool_call in tool_calls:
            tool_name = tool_call.function.name
            tool_args = json.loads(tool_call.function.arguments)

            if tool_name in AVAILABLE_TOOLS:
                handler = AVAILABLE_TOOLS[tool_name]["handler"]
                tool_result = await handler(tenant_id, **tool_args)
            else:
                tool_result = {"error": f"Unknown tool: {tool_name}"}

            messages_to_send.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": json.dumps(tool_result)
            })

    tool_was_used = bool(tool_calls)

    structured_instructions = {
        "role": "system",
        "content": (
            "Respond ONLY with valid JSON in this exact format:\n"
            '{"answer": "your answer here", "confidence": <0-100 integer>, '
            '"reasoning": "brief explanation of your confidence level"}\n\n'
            + (
                "A tool was already called and returned real, authoritative data above. "
                "If your answer is based on that tool result, confidence should be 80-100, "
                "since tool results are ground truth, not inference.\n\n"
                if tool_was_used else ""
            ) +
            "Confidence guidance:\n"
            "- 80-100: the context or tool result directly and completely answers the question\n"
            "- 40-79: partial information, or requires some inference\n"
            "- 0-39: no relevant information available"
        )
    }

    final_response = groq_client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        max_tokens=500,
        messages=messages_to_send + [structured_instructions],
        response_format={"type": "json_object"}
    )

    raw_reply = final_response.choices[0].message.content

    try:
        parsed = json.loads(raw_reply)
        answer = parsed.get("answer") or ""
        confidence = parsed.get("confidence")
        confidence = int(confidence) if confidence is not None else 0
        reasoning = parsed.get("reasoning") or ""
    except (json.JSONDecodeError, ValueError, TypeError):
        answer = raw_reply
        confidence = 0
        reasoning = "Failed to parse structured response"

    escalated = confidence < CONFIDENCE_THRESHOLD

    if escalated:
        asyncio.create_task(
            log_escalation(tenant_id, request.session_id, request.message, confidence, reasoning)
        )

    history.append({"role": "user", "content": request.message})
    history.append({"role": "assistant", "content": answer})
    save_history(request.session_id, history, redis_client)

    return {
        "session_id": request.session_id,
        "reply": answer,
        "confidence": confidence,
        "escalated": escalated,
        "reasoning": reasoning
    }
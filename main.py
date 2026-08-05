from fastapi import FastAPI, Header, HTTPException, Path
from pydantic import BaseModel
from dotenv import load_dotenv
import os
import json
import asyncio
import redis
from groq import Groq
from qdrant_client import QdrantClient, models
from database import get_tenant_config, resolve_tenant_from_api_key, log_escalation, get_order_status

load_dotenv()

app = FastAPI()
client = Groq(api_key=os.getenv("GROQ_API_KEY"))

r = redis.Redis(
    host=os.getenv("REDIS_HOST"),
    port=int(os.getenv("REDIS_PORT")),
    password=os.getenv("REDIS_PASSWORD"),
    ssl=True,
    decode_responses=True
)

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
COLLECTION_NAME = "nexusdesk_kb"
MAX_HISTORY_MESSAGES = 10
SESSION_TTL_SECONDS = 60 * 60 * 24
CONFIDENCE_THRESHOLD = 60  # below this, escalate instead of answering

AVAILABLE_TOOLS = {
    "check_order_status": {
        "schema": {
            "type": "function",
            "function": {
                "name": "check_order_status",
                "description": "Look up the current shipping status of a customer's order by order ID.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "order_id": {
                            "type": "string",
                            "description": "The order ID, e.g. '4521'"
                        }
                    },
                    "required": ["order_id"]
                }
            }
        },
        "handler": get_order_status,  # async function(tenant_id, order_id)
    }
}

qdrant = QdrantClient(
    url=os.getenv("QDRANT_URL"),
    api_key=os.getenv("QDRANT_API_KEY"),
)
qdrant.set_model(EMBEDDING_MODEL, cache_dir=os.getenv("FASTEMBED_CACHE_PATH"))


@app.get("/health")
def health_check():
    return {"status": "ok"}


class ChatRequest(BaseModel):
    session_id: str
    message: str


class DocumentUploadRequest(BaseModel):
    content: str
    source_name: str = "uploaded_document"


def get_history(session_id: str):
    raw = r.get(f"session:{session_id}")
    if raw is None:
        return []
    return json.loads(raw)


def save_history(session_id: str, history: list):
    trimmed = history[-MAX_HISTORY_MESSAGES:]
    r.set(f"session:{session_id}", json.dumps(trimmed), ex=SESSION_TTL_SECONDS)


def retrieve_context(query: str, tenant_id: str, top_k: int = 3):
    results = qdrant.query_points(
        collection_name=COLLECTION_NAME,
        query=models.Document(text=query, model=EMBEDDING_MODEL),
        query_filter=models.Filter(
            must=[
                models.FieldCondition(
                    key="tenant_id",
                    match=models.MatchValue(value=tenant_id)
                )
            ]
        ),
        limit=top_k,
    ).points

    chunks = [point.payload["text"] for point in results]
    return "\n\n".join(chunks)


def chunk_text(text: str, chunk_size: int = 300, overlap: int = 50):
    words = text.split()
    chunks = []
    start = 0
    while start < len(words):
        end = start + chunk_size
        chunk = " ".join(words[start:end])
        chunks.append(chunk)
        start += chunk_size - overlap
    return chunks


def ensure_collection_exists():
    if not qdrant.collection_exists(COLLECTION_NAME):
        qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=models.VectorParams(
                size=qdrant.get_embedding_size(EMBEDDING_MODEL),
                distance=models.Distance.COSINE
            )
        )
        qdrant.create_payload_index(
            collection_name=COLLECTION_NAME,
            field_name="tenant_id",
            field_schema=models.PayloadSchemaType.KEYWORD,
        )


@app.post("/chat")
async def chat(request: ChatRequest, x_api_key: str = Header(...)):
    tenant_id = await resolve_tenant_from_api_key(x_api_key)
    if tenant_id is None:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")

    tenant_config = await get_tenant_config(tenant_id, r)
    if tenant_config is None:
        return {"error": f"Unknown tenant: {tenant_id}"}

    retrieved_context = retrieve_context(request.message, tenant_id)
    history = get_history(request.session_id)

    allowed_tool_names = tenant_config.get("allowed_tools", [])
    tenant_tools = [
        AVAILABLE_TOOLS[name]["schema"]
        for name in allowed_tool_names
        if name in AVAILABLE_TOOLS
    ]
    print("DEBUG allowed_tool_names:", allowed_tool_names)
    print("DEBUG tenant_tools:", tenant_tools)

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

    # Phase 1: let the model decide whether to call a tool
    first_response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        max_tokens=500,
        messages=messages_to_send,
        tools=tenant_tools if tenant_tools else None,
    )

    first_message = first_response.choices[0].message
    tool_calls = getattr(first_message, "tool_calls", None)

    if tool_calls:
        # Execute each requested tool call for real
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
    final_response = client.chat.completions.create(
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
    save_history(request.session_id, history)

    return {
        "session_id": request.session_id,
        "reply": answer,
        "confidence": confidence,
        "escalated": escalated,
        "reasoning": reasoning
    }


@app.post("/tenants/{tenant_id}/documents")
async def upload_document(
    tenant_id: str = Path(...),
    body: DocumentUploadRequest = ...,
    x_api_key: str = Header(...)
):
    resolved_tenant_id = await resolve_tenant_from_api_key(x_api_key)
    if resolved_tenant_id is None:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")

    if resolved_tenant_id != tenant_id:
        raise HTTPException(
            status_code=403,
            detail="API key does not have access to this tenant"
        )

    ensure_collection_exists()

    chunks = chunk_text(body.content)
    documents = [models.Document(text=chunk, model=EMBEDDING_MODEL) for chunk in chunks]
    payloads = [
        {"tenant_id": tenant_id, "text": chunk, "source": body.source_name}
        for chunk in chunks
    ]

    existing_count = qdrant.count(collection_name=COLLECTION_NAME).count
    ids = list(range(existing_count, existing_count + len(chunks)))

    qdrant.upload_collection(
        collection_name=COLLECTION_NAME,
        vectors=documents,
        payload=payloads,
        ids=ids,
    )

    return {
        "tenant_id": tenant_id,
        "chunks_uploaded": len(chunks),
        "source": body.source_name
    }
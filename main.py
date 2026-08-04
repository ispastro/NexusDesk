from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
from dotenv import load_dotenv
import os
import json
import redis
from groq import Groq
from qdrant_client import QdrantClient, models
from database import get_tenant_config, resolve_tenant_from_api_key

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

    system_prompt = {
        "role": "system",
        "content": (
            f"{tenant_config['system_prompt']}\n\n"
            f"Context:\n{retrieved_context}"
        )
    }

    messages_to_send = [system_prompt] + history + [{"role": "user", "content": request.message}]

    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        max_tokens=500,
        messages=messages_to_send
    )
    reply_text = response.choices[0].message.content

    history.append({"role": "user", "content": request.message})
    history.append({"role": "assistant", "content": reply_text})
    save_history(request.session_id, history)

    return {
        "session_id": request.session_id,
        "reply": reply_text
    }
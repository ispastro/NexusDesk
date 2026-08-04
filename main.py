from fastapi import FastAPI, Header, HTTPException, Path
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
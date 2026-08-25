# NexusDesk

A multi-tenant AI customer support backend. Each business (tenant) gets its own isolated support agent, knowledge base, tool permissions, and conversation history — all served through a single API.

Built with FastAPI, LangGraph, Groq (Llama 3.3 70B), Qdrant, PostgreSQL, and Redis.

---

## How It Works

Every chat request runs through a LangGraph agent graph:

```
POST /chat
    │
    ├─ Auth: API key → tenant_id
    ├─ Load Redis conversation history
    │
    └─ nexus_graph.ainvoke()
         │
         ├─ retrieve_context_node
         │     Queries Qdrant for relevant KB chunks,
         │     filtered strictly by tenant_id.
         │
         ├─ call_model_node
         │     Builds a grounded system message, resolves
         │     which tools this tenant may use, calls Groq
         │     (Llama 3.3 70B) via LangChain.
         │
         ├─ execute_tools_node  (if model requests tools)
         │     Double-gates each call: global registry +
         │     tenant allowed_tools. Injects tenant_id
         │     server-side before every execution.
         │
         └─ loops back to call_model_node until no more
            tool calls, or hard cap of 3 rounds is hit.
    │
    ├─ Confidence scoring (second Groq call, structured JSON)
    ├─ Escalation logged async if confidence < 60
    └─ History saved to Redis
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| Web framework | FastAPI + Uvicorn |
| Agent orchestration | LangGraph |
| LLM | Groq — Llama 3.3 70B Versatile |
| Vector database | Qdrant Cloud |
| Embeddings | FastEmbed — `all-MiniLM-L6-v2` |
| Relational database | PostgreSQL (async via SQLAlchemy + asyncpg) |
| Cache / Session store | Redis (Upstash or self-hosted) |
| Containerisation | Docker |

---

## Project Structure

```
app/
├── agent/
│   ├── state.py        # AgentState TypedDict
│   ├── nodes.py        # retrieve_context, call_model, execute_tools
│   ├── router.py       # should_continue — tool cap + intent routing
│   └── graph.py        # compiled nexus_graph
├── db/
│   ├── models.py       # Tenant, ApiKey, Escalation, Order
│   └── session.py      # async SQLAlchemy session + init_db
├── routes/
│   ├── chat.py         # POST /chat
│   ├── documents.py    # POST /tenants/{id}/documents
│   ├── escalations.py  # GET/PATCH /tenants/{id}/escalations
│   ├── tenants.py      # PATCH /tenants/{id}
│   └── health.py       # GET /health
├── services/
│   ├── auth.py         # API key resolution
│   ├── memory.py       # Redis conversation history
│   ├── retrieval.py    # Qdrant vector search + chunking
│   ├── escalations.py  # Escalation DB operations
│   ├── tenants.py      # Tenant config with Redis cache
│   └── tools.py        # AVAILABLE_TOOLS registry
├── config.py           # Clients, constants, env validation
└── main.py             # FastAPI app, lifespan, error handler
scripts/
├── create_tables.py    # One-time DB schema creation
├── seed_tenant.py      # Create demo tenant
├── seed_api_key.py     # Generate API key
├── seed_orders.py      # Seed test order data
├── seed_pawcare.py     # Seed vet clinic demo tenant
├── ingest.py           # Ingest .txt KB files into Qdrant
└── update_tenant_tools.py
```

---

## Prerequisites

- Python 3.12+
- A running **PostgreSQL** instance (or [Neon](https://neon.tech) serverless)
- A running **Redis** instance (or [Upstash](https://upstash.com))
- A **Qdrant** instance (or [Qdrant Cloud](https://cloud.qdrant.io))
- A **Groq** API key — [console.groq.com](https://console.groq.com)

---

## Environment Variables

Create a `.env` file in the project root. The app will exit immediately at startup if any of these are missing.

```env
# Groq
GROQ_API_KEY=your_groq_api_key

# PostgreSQL
DATABASE_URL=postgresql+asyncpg://user:password@host/dbname

# Redis
REDIS_HOST=your_redis_host
REDIS_PORT=6379
REDIS_PASSWORD=your_redis_password

# Qdrant
QDRANT_URL=https://your-cluster.qdrant.io
QDRANT_API_KEY=your_qdrant_api_key

# FastEmbed model cache (writable path)
FASTEMBED_CACHE_PATH=/tmp/fastembed
```

---

## Running Locally

**1. Create and activate the virtual environment**

```bash
python -m venv vemv
source vemv/bin/activate
pip install -r requirements.txt
```

**2. First-time setup — run once**

```bash
# Create DB schema
python scripts/create_tables.py

# Create a demo tenant and API key
python scripts/seed_tenant.py
python scripts/seed_api_key.py      # prints your API key — save it

# Seed test orders (optional, enables check_order_status tool testing)
python scripts/seed_orders.py

# Ingest knowledge base documents
python scripts/ingest.py kb_sample.txt tenant_demo_saas
```

**3. Start the server**

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

API docs available at `http://localhost:8000/docs`.

---

## Running with Docker

```bash
docker build -t nexusdesk .

docker run \
  --env-file .env \
  -e FASTEMBED_CACHE_PATH=/tmp/fastembed \
  -p 8000:8000 \
  nexusdesk
```

The first run downloads the `all-MiniLM-L6-v2` embedding model (~90 MB). Mount a volume to persist the cache across container restarts:

```bash
docker run \
  --env-file .env \
  -e FASTEMBED_CACHE_PATH=/cache/fastembed \
  -v nexusdesk_cache:/cache/fastembed \
  -p 8000:8000 \
  nexusdesk
```

---

## API Reference

All endpoints (except `/health`) require an `X-API-Key` header. Each API key is scoped to a single tenant — cross-tenant requests are rejected with `403`.

### Health

```
GET /health
```

```json
{ "status": "ok" }
```

---

### Chat

```
POST /chat
X-API-Key: <key>
```

```json
{
  "session_id": "user-session-abc",
  "message": "Where is my order 4521?"
}
```

**Response**

```json
{
  "session_id": "user-session-abc",
  "reply": "Your order #4521 is currently in transit with FedEx. Expected delivery: Aug 16.",
  "confidence": 92,
  "escalated": false,
  "reasoning": "Answer based on authoritative tool result."
}
```

- `confidence` is a 0–100 score. Below 60 the question is automatically escalated for human review.
- `escalated: true` means the conversation has been logged in the escalations queue.

---

### Upload Knowledge Base Documents

```
POST /tenants/{tenant_id}/documents
X-API-Key: <key>
```

```json
{
  "content": "Our return policy allows returns within 30 days of purchase...",
  "source_name": "return_policy_v2"
}
```

```json
{
  "tenant_id": "tenant_demo_saas",
  "chunks_uploaded": 4,
  "source": "return_policy_v2"
}
```

---

### Update Tenant Configuration

```
PATCH /tenants/{tenant_id}
X-API-Key: <key>
```

```json
{
  "system_prompt": "You are a helpful agent for Acme Corp...",
  "allowed_tools": ["check_order_status"],
  "branding": { "primary_color": "#FF5733" }
}
```

All fields are optional — only the fields you send are updated. Config changes invalidate the Redis cache immediately (write-through).

---

### Escalations

**List unresolved escalations**

```
GET /tenants/{tenant_id}/escalations
X-API-Key: <key>
```

```json
{
  "tenant_id": "tenant_demo_saas",
  "count": 2,
  "escalations": [
    {
      "id": 1,
      "session_id": "user-session-abc",
      "question": "Can I get a refund after 90 days?",
      "confidence": 22,
      "reasoning": "No relevant information in KB",
      "created_at": "2026-08-14T17:42:00Z",
      "resolved": false
    }
  ]
}
```

**Resolve an escalation**

```
PATCH /tenants/{tenant_id}/escalations/{escalation_id}/resolve
X-API-Key: <key>
```

```json
{ "escalation_id": 1, "resolved": true }
```

---

## Multi-Tenancy & Security

- Every vector stored in Qdrant carries a `tenant_id` payload. All queries filter on this field — one tenant can never retrieve another's documents.
- `tenant_id` is always injected server-side into tool calls before execution. The model cannot override it, preventing IDOR attacks via prompt injection.
- Tools are double-gated: a tool must exist in the global registry **and** appear in the tenant's `allowed_tools` list before it executes.
- The LangGraph router enforces a hard cap of **3 tool-execution rounds** per turn to prevent runaway agentic loops.
- Tenant config is cached in Redis (6-hour TTL) with write-through invalidation — stale config is never served after an update.

---

## Data Models

| Model | Purpose |
|---|---|
| `Tenant` | Stores `system_prompt`, `allowed_tools`, and `branding` per business |
| `ApiKey` | Maps API keys to tenants; supports revocation via `is_active` |
| `Escalation` | Records low-confidence questions for human review |
| `Order` | Per-tenant order data used by the `check_order_status` tool |

---

## Adding a New Tool

1. Add an async handler and schema entry to `app/services/tools.py` following the existing `check_order_status` pattern.
2. Update the relevant tenant's `allowed_tools` via `PATCH /tenants/{id}` or `scripts/update_tenant_tools.py`.

The tool registry is built once at import time — no restarts needed for config changes, only for new tool code.

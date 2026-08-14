import os
import sys
from dotenv import load_dotenv
import redis
from groq import Groq
from qdrant_client import QdrantClient

load_dotenv()

# ---------------------------------------------------------------------------
# Required environment variables — fail fast at startup, not mid-request
# ---------------------------------------------------------------------------
_REQUIRED_ENV_VARS = [
    "GROQ_API_KEY",
    "REDIS_HOST",
    "REDIS_PORT",
    "REDIS_PASSWORD",
    "QDRANT_URL",
    "QDRANT_API_KEY",
    "DATABASE_URL",
    "FASTEMBED_CACHE_PATH",
]

_missing = [var for var in _REQUIRED_ENV_VARS if not os.getenv(var)]
if _missing:
    sys.exit(
        f"[nexusdesk] Missing required environment variables: {', '.join(_missing)}. "
        "Check your .env file or deployment secrets and restart."
    )

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
REDIS_HOST = os.getenv("REDIS_HOST")
REDIS_PORT = int(os.getenv("REDIS_PORT"))
REDIS_PASSWORD = os.getenv("REDIS_PASSWORD")
QDRANT_URL = os.getenv("QDRANT_URL")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
FASTEMBED_CACHE_PATH = os.getenv("FASTEMBED_CACHE_PATH")

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
COLLECTION_NAME = "nexusdesk_kb"
MAX_HISTORY_MESSAGES = 10
SESSION_TTL_SECONDS = 60 * 60 * 24
CONFIDENCE_THRESHOLD = 60

groq_client = Groq(api_key=GROQ_API_KEY)

redis_client = redis.Redis(
    host=REDIS_HOST,
    port=REDIS_PORT,
    password=REDIS_PASSWORD,
    ssl=True,
    decode_responses=True
)

qdrant_client = QdrantClient(
    url=QDRANT_URL,
    api_key=QDRANT_API_KEY,
)
qdrant_client.set_model(EMBEDDING_MODEL, cache_dir=FASTEMBED_CACHE_PATH)
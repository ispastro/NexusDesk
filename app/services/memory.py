import json
from app.config import MAX_HISTORY_MESSAGES, SESSION_TTL_SECONDS


def get_history(session_id: str, redis_client):
    raw = redis_client.get(f"session:{session_id}")
    if raw is None:
        return []
    return json.loads(raw)


def save_history(session_id: str, history: list, redis_client):
    trimmed = history[-MAX_HISTORY_MESSAGES:]
    redis_client.set(f"session:{session_id}", json.dumps(trimmed), ex=SESSION_TTL_SECONDS)
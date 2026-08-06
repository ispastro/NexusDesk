from qdrant_client import models
from app.config import COLLECTION_NAME, EMBEDDING_MODEL


def retrieve_context(query: str, tenant_id: str, qdrant_client, top_k: int = 3):
    results = qdrant_client.query_points(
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


def ensure_collection_exists(qdrant_client):
    if not qdrant_client.collection_exists(COLLECTION_NAME):
        qdrant_client.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=models.VectorParams(
                size=qdrant_client.get_embedding_size(EMBEDDING_MODEL),
                distance=models.Distance.COSINE
            )
        )
        qdrant_client.create_payload_index(
            collection_name=COLLECTION_NAME,
            field_name="tenant_id",
            field_schema=models.PayloadSchemaType.KEYWORD,
        )
import sys
from app.config import qdrant_client, EMBEDDING_MODEL, COLLECTION_NAME
from app.services.retrieval import chunk_text, ensure_collection_exists
from qdrant_client import models


def ingest(filepath: str, tenant_id: str):
    with open(filepath, "r") as f:
        raw_text = f.read()

    chunks = chunk_text(raw_text)
    print(f"Split into {len(chunks)} chunks")

    ensure_collection_exists(qdrant_client)

    documents = [models.Document(text=chunk, model=EMBEDDING_MODEL) for chunk in chunks]
    payloads = [{"tenant_id": tenant_id, "text": chunk} for chunk in chunks]

    existing_count = qdrant_client.count(collection_name=COLLECTION_NAME).count
    ids = list(range(existing_count, existing_count + len(chunks)))

    qdrant_client.upload_collection(
        collection_name=COLLECTION_NAME,
        vectors=documents,
        payload=payloads,
        ids=ids,
    )
    print(f"Uploaded {len(chunks)} chunks for tenant '{tenant_id}'")


if __name__ == "__main__":
    filepath = sys.argv[1]
    tenant_id = sys.argv[2]
    ingest(filepath, tenant_id)

from dotenv import load_dotenv
import os
from qdrant_client import QdrantClient, models

load_dotenv()

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
COLLECTION_NAME = "nexusdesk_kb"
TENANT_ID = "tenant_demo_saas"  # hardcoded for now — one tenant, Phase 4 makes this dynamic

qdrant = QdrantClient(
    url=os.getenv("QDRANT_URL"),
    api_key=os.getenv("QDRANT_API_KEY"),
)
qdrant.set_model(EMBEDDING_MODEL, cache_dir=os.getenv("FASTEMBED_CACHE_PATH"))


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


def ingest(filepath: str):
    with open(filepath, "r") as f:
        raw_text = f.read()

    chunks = chunk_text(raw_text)
    print(f"Split into {len(chunks)} chunks")

    if not qdrant.collection_exists(COLLECTION_NAME):
        qdrant.create_collection(
            collection_name=COLLECTION_NAME,
            vectors_config=models.VectorParams(
                size=qdrant.get_embedding_size(EMBEDDING_MODEL),
                distance=models.Distance.COSINE
            )
        )
        print(f"Created collection: {COLLECTION_NAME}")

    documents = [models.Document(text=chunk, model=EMBEDDING_MODEL) for chunk in chunks]
    payloads = [{"tenant_id": TENANT_ID, "text": chunk} for chunk in chunks]
    ids = list(range(len(chunks)))

    qdrant.upload_collection(
        collection_name=COLLECTION_NAME,
        vectors=documents,
        payload=payloads,
        ids=ids,
    )
    print(f"Uploaded {len(chunks)} chunks for tenant '{TENANT_ID}'")


if __name__ == "__main__":
    ingest("kb_sample.txt")
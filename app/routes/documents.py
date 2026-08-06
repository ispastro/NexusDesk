from fastapi import APIRouter, Header, HTTPException, Path
from pydantic import BaseModel
from qdrant_client import models
from app.config import qdrant_client, EMBEDDING_MODEL, COLLECTION_NAME
from app.services.auth import resolve_tenant_from_api_key
from app.services.retrieval import chunk_text, ensure_collection_exists

router = APIRouter()


class DocumentUploadRequest(BaseModel):
    content: str
    source_name: str = "uploaded_document"


@router.post("/tenants/{tenant_id}/documents")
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

    ensure_collection_exists(qdrant_client)

    chunks = chunk_text(body.content)
    documents = [models.Document(text=chunk, model=EMBEDDING_MODEL) for chunk in chunks]
    payloads = [
        {"tenant_id": tenant_id, "text": chunk, "source": body.source_name}
        for chunk in chunks
    ]

    existing_count = qdrant_client.count(collection_name=COLLECTION_NAME).count
    ids = list(range(existing_count, existing_count + len(chunks)))

    qdrant_client.upload_collection(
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
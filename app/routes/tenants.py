from fastapi import APIRouter, Header, HTTPException, Path
from pydantic import BaseModel
from typing import Optional
from app.config import redis_client
from app.services.auth import resolve_tenant_from_api_key
from app.services.tenants import update_tenant_config

router = APIRouter()


class TenantUpdateRequest(BaseModel):
    system_prompt: Optional[str] = None
    allowed_tools: Optional[list] = None
    branding: Optional[dict] = None


@router.patch("/tenants/{tenant_id}")
async def update_tenant(
    tenant_id: str = Path(...),
    body: TenantUpdateRequest = ...,
    x_api_key: str = Header(...)
):
    resolved_tenant_id = await resolve_tenant_from_api_key(x_api_key)
    if resolved_tenant_id is None:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    if resolved_tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="API key does not have access to this tenant")

    updated = await update_tenant_config(tenant_id, redis_client, body.model_dump())
    if updated is None:
        raise HTTPException(status_code=404, detail="Tenant not found")

    return updated
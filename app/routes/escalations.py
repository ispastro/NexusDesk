from fastapi import APIRouter, Header, HTTPException, Path
from app.services.auth import resolve_tenant_from_api_key
from app.services.escalations import get_escalations, resolve_escalation

router = APIRouter()


@router.get("/tenants/{tenant_id}/escalations")
async def list_escalations(
    tenant_id: str = Path(...),
    x_api_key: str = Header(...)
):
    resolved_tenant_id = await resolve_tenant_from_api_key(x_api_key)
    if resolved_tenant_id is None:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    if resolved_tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="API key does not have access to this tenant")

    escalations = await get_escalations(tenant_id)
    return {"tenant_id": tenant_id, "count": len(escalations), "escalations": escalations}


@router.patch("/tenants/{tenant_id}/escalations/{escalation_id}/resolve")
async def mark_resolved(
    tenant_id: str = Path(...),
    escalation_id: int = Path(...),
    x_api_key: str = Header(...)
):
    resolved_tenant_id = await resolve_tenant_from_api_key(x_api_key)
    if resolved_tenant_id is None:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    if resolved_tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="API key does not have access to this tenant")

    result_id = await resolve_escalation(tenant_id, escalation_id)
    if result_id is None:
        raise HTTPException(status_code=404, detail="Escalation not found")

    return {"escalation_id": result_id, "resolved": True}
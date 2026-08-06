import json
from sqlalchemy import select
from app.db.session import async_session
from app.db.models import Tenant

CONFIG_CACHE_TTL_SECONDS = 60 * 60 * 6  # 6 hours — safety net, not primary invalidation mechanism


async def get_tenant_config(tenant_id: str, redis_client):
    cache_key = f"tenant_config:{tenant_id}"

    cached = redis_client.get(cache_key)
    if cached is not None:
        return json.loads(cached)

    async with async_session() as session:
        result = await session.execute(
            select(Tenant).where(Tenant.id == tenant_id)
        )
        tenant = result.scalar_one_or_none()

        if tenant is None:
            return None

        config = {
            "id": tenant.id,
            "name": tenant.name,
            "system_prompt": tenant.system_prompt,
            "allowed_tools": tenant.allowed_tools,
            "branding": tenant.branding,
        }

    redis_client.set(cache_key, json.dumps(config), ex=CONFIG_CACHE_TTL_SECONDS)
    return config
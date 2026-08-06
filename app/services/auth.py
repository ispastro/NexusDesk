from sqlalchemy import select
from datetime import datetime, timezone
from app.db.session import async_session
from app.db.models import ApiKey


async def resolve_tenant_from_api_key(api_key: str):
    async with async_session() as session:
        result = await session.execute(
            select(ApiKey).where(ApiKey.id == api_key, ApiKey.is_active == True)
        )
        key_record = result.scalar_one_or_none()

        if key_record is None:
            return None

        key_record.last_used_at = datetime.now(timezone.utc)
        await session.commit()

        return key_record.tenant_id
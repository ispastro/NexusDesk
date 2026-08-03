from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base, Mapped, mapped_column
from sqlalchemy import String, JSON, select
import os
import json
from dotenv import load_dotenv


load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

engine = create_async_engine(DATABASE_URL, echo=True)
async_session = async_sessionmaker(engine, expire_on_commit=False)

Base = declarative_base()


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    system_prompt: Mapped[str] = mapped_column(String, nullable=False)
    allowed_tools: Mapped[list] = mapped_column(JSON, default=list)
    branding: Mapped[dict] = mapped_column(JSON, default=dict)


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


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
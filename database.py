from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base, Mapped, mapped_column
from datetime import datetime, timezone
from sqlalchemy import String, JSON, select, ForeignKey, Boolean, DateTime, Integer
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


class ApiKey(Base):
    __tablename__ = "api_keys"

    id: Mapped[str] = mapped_column(String, primary_key=True)  # the actual key value
    tenant_id: Mapped[str] = mapped_column(String, ForeignKey("tenants.id"), nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)  # e.g. "Production Widget"
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)


class Escalation(Base):
    __tablename__ = "escalations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String, ForeignKey("tenants.id"), nullable=False)
    session_id: Mapped[str] = mapped_column(String, nullable=False)
    question: Mapped[str] = mapped_column(String, nullable=False)
    confidence: Mapped[int] = mapped_column(Integer, nullable=False)
    reasoning: Mapped[str] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

class Order(Base):
    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String, primary_key=True)  # order_id
    tenant_id: Mapped[str] = mapped_column(String, ForeignKey("tenants.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    eta: Mapped[str] = mapped_column(String, nullable=True)
    carrier: Mapped[str] = mapped_column(String, nullable=True)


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


async def log_escalation(tenant_id: str, session_id: str, question: str, confidence: int, reasoning: str):
    async with async_session() as session:
        escalation = Escalation(
            tenant_id=tenant_id,
            session_id=session_id,
            question=question,
            confidence=confidence,
            reasoning=reasoning,
        )
        session.add(escalation)
        await session.commit()    


async def get_order_status(tenant_id: str, order_id: str):
    async with async_session() as session:
        result = await session.execute(
            select(Order).where(Order.id == order_id, Order.tenant_id == tenant_id)
        )
        order = result.scalar_one_or_none()
        if order is None:
            return {"error": f"No order found with ID {order_id}"}
        return {"status": order.status, "eta": order.eta, "carrier": order.carrier}        
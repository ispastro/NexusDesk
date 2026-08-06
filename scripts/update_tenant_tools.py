import asyncio
from app.db.session import async_session
from app.db.models import Tenant
from sqlalchemy import select


async def update():
    async with async_session() as session:
        result = await session.execute(select(Tenant).where(Tenant.id == "tenant_demo_saas"))
        tenant = result.scalar_one()
        tenant.allowed_tools = ["check_order_status"]
        await session.commit()
        print("Updated tenant_demo_saas allowed_tools:", tenant.allowed_tools)


if __name__ == "__main__":
    asyncio.run(update())

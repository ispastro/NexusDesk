import asyncio
from app.db.session import async_session
from app.db.models import Tenant
from sqlalchemy import select


async def seed():
    async with async_session() as session:
        existing = await session.execute(
            select(Tenant).where(Tenant.id == "tenant_demo_saas")
        )
        if existing.scalar_one_or_none():
            print("Tenant 'tenant_demo_saas' already exists, skipping.")
            return

        tenant = Tenant(
            id="tenant_demo_saas",
            name="Demo SaaS Co",
            system_prompt=(
                "You are a helpful support agent for Demo SaaS Co. "
                "Answer using ONLY the provided context. If the answer isn't "
                "in the context, say you don't have that information."
            ),
            allowed_tools=[],
            branding={"primary_color": "#4F46E5", "logo_url": None},
        )
        session.add(tenant)
        await session.commit()
        print("Seeded tenant: tenant_demo_saas")


if __name__ == "__main__":
    asyncio.run(seed())

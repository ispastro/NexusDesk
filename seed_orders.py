import asyncio
from database import async_session, Order


async def seed():
    async with async_session() as session:
        orders = [
            Order(id="4521", tenant_id="tenant_demo_saas", status="shipped", eta="August 6", carrier="FedEx"),
            Order(id="4522", tenant_id="tenant_demo_saas", status="processing", eta="August 9", carrier=None),
        ]
        for o in orders:
            session.add(o)
        await session.commit()
        print("Seeded 2 orders for tenant_demo_saas")


if __name__ == "__main__":
    asyncio.run(seed())
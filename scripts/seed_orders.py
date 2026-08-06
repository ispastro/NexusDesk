import asyncio
from app.db.session import async_session
from app.db.models import Order
from sqlalchemy import select


async def seed():
    orders_to_seed = [
        Order(id="4521", tenant_id="tenant_demo_saas", status="shipped", eta="August 6", carrier="FedEx"),
        Order(id="4522", tenant_id="tenant_demo_saas", status="processing", eta="August 9", carrier=None),
    ]

    async with async_session() as session:
        for order in orders_to_seed:
            existing = await session.execute(select(Order).where(Order.id == order.id))
            if existing.scalar_one_or_none():
                print(f"Order {order.id} already exists, skipping.")
                continue
            session.add(order)
            print(f"Seeding order {order.id}")
        await session.commit()


if __name__ == "__main__":
    asyncio.run(seed())
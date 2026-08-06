from sqlalchemy import select
from app.db.session import async_session
from app.db.models import Order


async def get_order_status(tenant_id: str, order_id: str):
    async with async_session() as session:
        result = await session.execute(
            select(Order).where(Order.id == order_id, Order.tenant_id == tenant_id)
        )
        order = result.scalar_one_or_none()
        if order is None:
            return {"error": f"No order found with ID {order_id}"}
        return {"status": order.status, "eta": order.eta, "carrier": order.carrier}


AVAILABLE_TOOLS = {
    "check_order_status": {
        "schema": {
            "type": "function",
            "function": {
                "name": "check_order_status",
                "description": "Look up the current shipping status of a customer's order by order ID.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "order_id": {
                            "type": "string",
                            "description": "The order ID, e.g. '4521'"
                        }
                    },
                    "required": ["order_id"]
                }
            }
        },
        "handler": get_order_status,
    }
}
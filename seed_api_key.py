import asyncio
import secrets
from database import async_session, ApiKey


def generate_api_key():
    return "nxd_" + secrets.token_urlsafe(32)


async def seed():
    key_value = generate_api_key()

    async with async_session() as session:
        api_key = ApiKey(
            id=key_value,
            tenant_id="tenant_demo_saas",
            name="Local Dev Testing",
            is_active=True,
        )
        session.add(api_key)
        await session.commit()

    print(f"Created API key for tenant_demo_saas:\n{key_value}")
    print("\nSave this now — you'll need it for testing.")


if __name__ == "__main__":
    asyncio.run(seed())
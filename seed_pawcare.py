import asyncio
from database import async_session, Tenant, ApiKey
from sqlalchemy import select
import secrets


def generate_api_key():
    return "nxd_" + secrets.token_urlsafe(32)


async def seed():
    async with async_session() as session:
        existing = await session.execute(
            select(Tenant).where(Tenant.id == "tenant_pawcare_vet")
        )
        if existing.scalar_one_or_none():
            print("Tenant 'tenant_pawcare_vet' already exists, skipping.")
            return

        tenant = Tenant(
            id="tenant_pawcare_vet",
            name="PawCare Animal Clinic",
            system_prompt=(
                "You are a helpful support assistant for PawCare Animal Clinic. "
                "Answer using ONLY the provided context. If the answer isn't in "
                "the context, say you don't have that information and suggest "
                "the customer call the clinic directly."
            ),
            allowed_tools=[],
            branding={"primary_color": "#2D9C6F", "logo_url": None},
        )
        session.add(tenant)
        await session.commit()  # tenant must exist in the DB before we insert a key referencing it
        print("Seeded tenant: tenant_pawcare_vet")

    async with async_session() as session:
        key_value = generate_api_key()
        api_key = ApiKey(
            id=key_value,
            tenant_id="tenant_pawcare_vet",
            name="Local Dev Testing",
            is_active=True,
        )
        session.add(api_key)
        await session.commit()

        print(f"API key:\n{key_value}")
        print("\nSave this now — you'll need it for testing.")


if __name__ == "__main__":
    asyncio.run(seed())
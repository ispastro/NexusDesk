from sqlalchemy import select
from app.db.session import async_session
from app.db.models import Escalation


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


async def get_escalations(tenant_id: str, resolved: bool = False):
    async with async_session() as session:
        result = await session.execute(
            select(Escalation)
            .where(Escalation.tenant_id == tenant_id, Escalation.resolved == resolved)
            .order_by(Escalation.created_at.desc())
        )
        escalations = result.scalars().all()
        return [
            {
                "id": e.id,
                "session_id": e.session_id,
                "question": e.question,
                "confidence": e.confidence,
                "reasoning": e.reasoning,
                "created_at": e.created_at.isoformat(),
                "resolved": e.resolved,
            }
            for e in escalations
        ]


async def resolve_escalation(tenant_id: str, escalation_id: int):
    async with async_session() as session:
        result = await session.execute(
            select(Escalation).where(Escalation.id == escalation_id, Escalation.tenant_id == tenant_id)
        )
        escalation = result.scalar_one_or_none()
        if escalation is None:
            return None
        escalation.resolved = True
        await session.commit()
        return escalation.id
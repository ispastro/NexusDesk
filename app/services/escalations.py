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
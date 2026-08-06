from fastapi import FastAPI
from app.routes import health, chat, documents

app = FastAPI()

app.include_router(health.router)
app.include_router(chat.router)
app.include_router(documents.router)
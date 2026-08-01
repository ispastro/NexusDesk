from fastapi import FastAPI
from pydantic  import BaseModel
from dotenv import load_dotenv
import os
import redis
import json

from groq import Groq
load_dotenv()
app =FastAPI()

client = Groq(api_key=os.getenv("GROQ_API_KEY"))

r = redis.Redis(
      host=os.getenv("REDIS_HOST"),
      port=os.getenv("REDIS_PORT"),
      password=os.getenv("REDIS_PASSWORD"),
      ssl=True,
      decode_responses=True
)
MAX_HISTORY_MESSAGES = 10
SESSION_TTL_SECONDS = 60*60*24  # 24 hour

@app.get("/health")
async def root():
    return {"status": "Ok"}


class ChatRequest(BaseModel):
       session_id:str
       message:str

def get_history(session_id:str):
      raw =r.get(f"session:{session_id}")
      if raw is None:
            return []
      return json.loads(raw)  
def save_history(session_id:str,history:list):
      trimmed = history[-MAX_HISTORY_MESSAGES:]
      r.set(f"session:{session_id}",json.dumps(trimmed),ex=SESSION_TTL_SECONDS)


@app.post("/chat")
def chat(request: ChatRequest):
      history =get_history(request.session_id)
      history.append({"role":"user","content":request.message})

      response =client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            max_tokens=500,
            messages=history
      )
      reply_text =response.choices[0].message.content
      history.append({"role":"assistant","content":reply_text})
      save_history(request.session_id,history)
      return {
            "session_id": request.session_id,
            "reply": reply_text
      }   



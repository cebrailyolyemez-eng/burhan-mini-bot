import asyncio
import os
from fastapi import FastAPI
import httpx

BOT_TOKEN = os.getenv("BOT_TOKEN", "9020148302:AAHBT4VaWlbRhWohRLPT6sB1LV1HqNyJ_qI").strip()
CHAT_ID = os.getenv("CHAT_ID", "-1006035425498").strip()
INTERVAL = int(os.getenv("INTERVAL", "30"))
MESSAGE = os.getenv("MESSAGE", "Bot aktif.")

app = FastAPI()
task: asyncio.Task | None = None


async def send_msg(text: str):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(url, json={"chat_id": CHAT_ID, "text": text})
        print("TG_RESPONSE:", r.status_code, r.text, flush=True)


async def loop_worker():
    await send_msg(f"{MESSAGE} (başlatıldı)")
    while True:
        await asyncio.sleep(INTERVAL)
        await send_msg(MESSAGE)


@app.on_event("startup")
async def on_startup():
    global task
    if BOT_TOKEN and CHAT_ID:
        task = asyncio.create_task(loop_worker())
    else:
        print("BOT_TOKEN veya CHAT_ID eksik", flush=True)


@app.get("/")
async def root():
    return {"status": "ok", "chat_id": CHAT_ID}

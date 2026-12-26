import asyncio, json, os, urllib.request
from fastapi import FastAPI

TOKEN = os.getenv("BOT_TOKEN", "9020148302:AAHBT4VaWlbRhWohRLPT6sB1LV1HqNyJ_qI").strip()
CHAT_ID = os.getenv("CHAT_ID", "-1006035425498").strip()
app = FastAPI()

TEXTS = [
    "anan1n", "amc1na", "si0n g1bi b0dozlama gireceğ1m", "anan1n am1na", "anan1n suratına",
    "şamar1 bas4r", "dişler1ni avucuna döker1mxd", "anan1n kan1nı", "vamp1r dr4cula g1bi", "em3ceğim",
    "anan1n am1na", "z1pkın il3", "at3ş ed3ceğim", "anan1n amc1na bas4r", "dön3r tekm3 at4cağımxd",
]

def send(text):
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/sendMessage",
        data=json.dumps({"chat_id": CHAT_ID, "text": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        print("TG:", r.status, text, flush=True)

async def worker():
    while True:
        for t in TEXTS:
            await asyncio.to_thread(send, t)
            await asyncio.sleep(30)

@app.on_event("startup")
async def startup():
    asyncio.create_task(worker())

@app.get("/")
def root():
    return {"ok": True, "count": len(TEXTS)}

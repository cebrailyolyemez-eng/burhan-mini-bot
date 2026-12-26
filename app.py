import asyncio, json, os, urllib.request
from pathlib import Path
from fastapi import FastAPI
from telethon import TelegramClient
from telethon.sessions import StringSession

app = FastAPI()

API_ID = int(os.getenv("API_ID", "0") or "0")
API_HASH = os.getenv("API_HASH", "").strip()

# Her slot: (txt_dosyasi, bot_token, string_session, chat_id)
# string_session doluysa userbot (Telethon), bossa bot_token ile Bot API calisir.
SLOTS = [
    (
        Path("anan1n amc1na,bas4r dön3r tekm3 at4cağım, anan1n am1na, si0n g1bi b0dozlama gireceğim,anan1n am1na,b0zuk p4ra at4rım,anan1n am1na zebel mühr7 bas4rım,anan1,l0kel boya fırçası il3,baştan aşşağıya boy4rım,an4na not3r imz4sı at4cağ1mxd"),
        os.getenv("TOKEN_1", "9020148302:AAHBT4VaWlbRhWohRLPT6sB1LV1HqNyJ_qI").strip(),
        os.getenv("SESSION_1", "").strip(),
        os.getenv("CHAT_1", "-1006035425498").strip(),
    ),
    (
        Path("2.txt"),
        os.getenv("TOKEN_2", "").strip(),
        os.getenv("SESSION_2", "").strip(),
        os.getenv("CHAT_2", "").strip(),
    ),
    (
        Path("3.txt"),
        os.getenv("TOKEN_3", "").strip(),
        os.getenv("SESSION_3", "").strip(),
        os.getenv("CHAT_3", "").strip(),
    ),
]


def read_lines(path: Path):
    if not path.exists():
        return []
    return [x.strip() for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def send_bot(token: str, chat_id: str, text: str):
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps({"chat_id": chat_id, "text": text}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as r:
        print("BOT:", chat_id, r.status, text, flush=True)


def parse_chat_id(chat_id: str):
    try:
        return int(chat_id)
    except ValueError:
        return chat_id


async def user_worker(path: Path, session_str: str, chat_id: str):
    if not API_ID or not API_HASH:
        print("USER_ERR: API_ID veya API_HASH eksik", flush=True)
        return
    target = parse_chat_id(chat_id)
    client = TelegramClient(StringSession(session_str), API_ID, API_HASH)
    await client.start()
    try:
        while True:
            lines = read_lines(path)
            if not lines:
                await asyncio.sleep(30)
                continue
            for line in lines:
                await client.send_message(target, line)
                print("USER:", chat_id, "200", line, flush=True)
                await asyncio.sleep(30)
    finally:
        await client.disconnect()


async def bot_worker(path: Path, token: str, chat_id: str):
    while True:
        lines = read_lines(path)
        if not lines:
            await asyncio.sleep(30)
            continue
        for line in lines:
            await asyncio.to_thread(send_bot, token, chat_id, line)
            await asyncio.sleep(30)


@app.on_event("startup")
async def startup():
    for path, token, session_str, chat_id in SLOTS:
        if not chat_id:
            continue
        if session_str:
            asyncio.create_task(user_worker(path, session_str, chat_id))
        elif token:
            asyncio.create_task(bot_worker(path, token, chat_id))


@app.get("/")
def root():
    return {"ok": True}

import asyncio
import json
import os
import re
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from telethon import TelegramClient
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession

APP_DIR = Path(__file__).parent
DATA_DIR = APP_DIR / "data"
MEDIA_DIR = DATA_DIR / "media"
STATE_FILE = DATA_DIR / "state.json"
CONFIG_FILE = DATA_DIR / "config.json"

DATA_DIR.mkdir(parents=True, exist_ok=True)
MEDIA_DIR.mkdir(parents=True, exist_ok=True)

API_ID = int(os.getenv("TG_API_ID", "0") or "0")
API_HASH = os.getenv("TG_API_HASH", "")

ACCOUNT_DEFS = [
    {"id": "bot1", "label": "Bot #1", "kind": "bot"},
    {"id": "bot2", "label": "Bot #2", "kind": "bot"},
    {"id": "bot3", "label": "Bot #3", "kind": "bot"},
    {"id": "user1", "label": "Userbot #1", "kind": "user"},
    {"id": "user2", "label": "Userbot #2", "kind": "user"},
]

def default_config() -> dict:
    accounts = {}
    for d in ACCOUNT_DEFS:
        accounts[d["id"]] = {
            "credential": "",
            "chat_id": "",
            "delay": 15,
            "messages_text": "",
            "media_file": "",
            "loop": True,
            "enabled": False,
        }
    return {"accounts": accounts}

def load_json(path: Path, fallback: dict) -> dict:
    if not path.exists():
        return fallback
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return fallback

def save_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)

config_data = load_json(CONFIG_FILE, default_config())
for d in ACCOUNT_DEFS:
    config_data.setdefault("accounts", {}).setdefault(d["id"], default_config()["accounts"][d["id"]])

state_data = load_json(STATE_FILE, {"cursors": {}, "status": {}, "logs": []})

tasks: Dict[str, asyncio.Task] = {}
stop_events: Dict[str, asyncio.Event] = {}

def add_log(acc_id: str, msg: str) -> None:
    entry = f"[{acc_id}] {msg}"
    logs = state_data.setdefault("logs", [])
    logs.append(entry)
    if len(logs) > 250:
        del logs[:-250]
    save_json(STATE_FILE, state_data)

def parse_chat_ids(raw: str) -> List[str]:
    parts = [p.strip() for p in re.split(r"[,\n;\s]+", raw or "") if p.strip()]
    return parts

def parse_messages(raw: str) -> List[str]:
    lines = [line.strip() for line in (raw or "").splitlines() if line.strip()]
    return lines

def safe_filename(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name or "upload")

async def send_via_bot(token: str, chat_id: str, text: str, media_path: Optional[Path]) -> None:
    import urllib.request
    import mimetypes
    import uuid

    base = f"https://api.telegram.org/bot{token}"
    if media_path and media_path.exists():
        boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
        mime = mimetypes.guess_type(media_path.name)[0] or "application/octet-stream"
        is_image = mime.startswith("image/")
        method = "sendPhoto" if is_image else "sendDocument"
        field_name = "photo" if is_image else "document"

        body = bytearray()
        def add_field(k: str, v: str):
            body.extend(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())

        add_field("chat_id", chat_id)
        if text:
            add_field("caption", text)

        file_bytes = media_path.read_bytes()
        body.extend(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{media_path.name}\"\r\nContent-Type: {mime}\r\n\r\n".encode()
        )
        body.extend(file_bytes)
        body.extend(f"\r\n--{boundary}--\r\n".encode())

        req = urllib.request.Request(
            f"{base}/{method}",
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        def _do():
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        await asyncio.to_thread(_do)
    else:
        payload = json.dumps({"chat_id": chat_id, "text": text}).encode()
        req = urllib.request.Request(
            f"{base}/sendMessage",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        def _do():
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.read()
        await asyncio.to_thread(_do)

async def worker_loop(acc_def: dict) -> None:
    acc_id = acc_def["id"]
    kind = acc_def["kind"]
    stop_ev = stop_events[acc_id]
    state_data.setdefault("status", {})[acc_id] = "çalışıyor"
    add_log(acc_id, "döngü başlatıldı")

    client: Optional[TelegramClient] = None
    try:
        if kind == "user":
            cfg = config_data["accounts"][acc_id]
            session_str = (cfg.get("credential") or "").strip()
            if not API_ID or not API_HASH or not session_str:
                add_log(acc_id, "HATA: TG_API_ID, TG_API_HASH veya StringSession eksik")
                state_data["status"][acc_id] = "hata"
                return
            client = TelegramClient(StringSession(session_str), API_ID, API_HASH)
            await client.connect()
            if not await client.is_user_authorized():
                add_log(acc_id, "HATA: StringSession yetkili değil")
                state_data["status"][acc_id] = "hata"
                return

        while not stop_ev.is_set():
            cfg = config_data["accounts"][acc_id]
            cred = (cfg.get("credential") or "").strip()
            chat_ids = parse_chat_ids(cfg.get("chat_id", ""))
            messages = parse_messages(cfg.get("messages_text", ""))
            delay = max(2, int(cfg.get("delay") or 15))
            loop_enabled = bool(cfg.get("loop", True))
            media_name = (cfg.get("media_file") or "").strip()
            media_path = (MEDIA_DIR / media_name) if media_name else None

            if not cred or not chat_ids:
                add_log(acc_id, "credential veya chat_id boş, bekleniyor...")
                await asyncio.sleep(5)
                continue

            cursors = state_data.setdefault("cursors", {})
            idx = int(cursors.get(acc_id, 0))
            text = messages[idx % len(messages)] if messages else ""

            for cid in chat_ids:
                if stop_ev.is_set():
                    break
                target: object = int(cid) if re.fullmatch(r"-?\d+", cid) else cid
                try:
                    if kind == "bot":
                        await send_via_bot(cred, str(target), text, media_path)
                    else:
                        assert client is not None
                        if not client.is_connected():
                            await client.connect()
                        if media_path and media_path.exists():
                            await client.send_file(target, str(media_path), caption=text or None)
                        else:
                            await client.send_message(target, text or " ")
                    add_log(acc_id, f"gönderildi -> {cid} (#{idx % max(1, len(messages))})")
                except FloodWaitError as e:
                    wait_s = int(e.seconds) + 2
                    add_log(acc_id, f"FLOOD_WAIT {wait_s}s bekleniyor...")
                    state_data["status"][acc_id] = f"flood_wait ({wait_s}s)"
                    await asyncio.sleep(wait_s)
                    state_data["status"][acc_id] = "çalışıyor"
                except Exception as e:
                    add_log(acc_id, f"hata ({cid}): {e}")
                    if kind == "user" and client is not None:
                        try:
                            await client.disconnect()
                            await asyncio.sleep(3)
                            await client.connect()
                        except Exception:
                            pass

            next_idx = idx + 1
            if messages and next_idx >= len(messages):
                if loop_enabled:
                    cursors[acc_id] = 0
                    save_json(STATE_FILE, state_data)
                else:
                    add_log(acc_id, "tek seferlik gönderim bitti (döner döngü kapalı)")
                    cfg["enabled"] = False
                    save_json(CONFIG_FILE, config_data)
                    break
            else:
                cursors[acc_id] = next_idx
                save_json(STATE_FILE, state_data)

            # Bekleme süresi (stop_ev ile erken çıkılabilir)
            for _ in range(delay):
                if stop_ev.is_set():
                    break
                await asyncio.sleep(1)

    finally:
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass
        state_data.setdefault("status", {})[acc_id] = "durdu"
        save_json(STATE_FILE, state_data)
        add_log(acc_id, "döngü durduruldu")

async def start_account(acc_id: str) -> None:
    if acc_id in tasks and not tasks[acc_id].done():
        return
    acc_def = next(d for d in ACCOUNT_DEFS if d["id"] == acc_id)
    ev = asyncio.Event()
    stop_events[acc_id] = ev
    config_data["accounts"][acc_id]["enabled"] = True
    save_json(CONFIG_FILE, config_data)
    tasks[acc_id] = asyncio.create_task(worker_loop(acc_def))

async def stop_account(acc_id: str) -> None:
    config_data["accounts"][acc_id]["enabled"] = False
    save_json(CONFIG_FILE, config_data)
    ev = stop_events.get(acc_id)
    if ev:
        ev.set()
    t = tasks.get(acc_id)
    if t and not t.done():
        try:
            await asyncio.wait_for(t, timeout=5)
        except Exception:
            pass

app = FastAPI(title="Burhan Mini-Bot")
app.mount("/media", StaticFiles(directory=str(MEDIA_DIR)), name="media")

@app.on_event("startup")
async def on_startup():
    for d in ACCOUNT_DEFS:
        acc_id = d["id"]
        if config_data["accounts"][acc_id].get("enabled"):
            await start_account(acc_id)

@app.on_event("shutdown")
async def on_shutdown():
    for d in ACCOUNT_DEFS:
        await stop_account(d["id"])

@app.get("/api/state")
async def get_state():
    return JSONResponse({
        "defs": ACCOUNT_DEFS,
        "config": config_data,
        "status": state_data.get("status", {}),
        "cursors": state_data.get("cursors", {}),
        "logs": state_data.get("logs", [])[-120:],
    })

@app.post("/api/save/{acc_id}")
async def save_account(
    acc_id: str,
    credential: str = Form(""),
    chat_id: str = Form(""),
    delay: int = Form(15),
    messages_text: str = Form(""),
    loop: str = Form("true"),
    txt_file: Optional[UploadFile] = File(None),
    media_file: Optional[UploadFile] = File(None),
):
    if acc_id not in config_data["accounts"]:
        return JSONResponse({"ok": False, "error": "invalid account"}, status_code=404)

    cfg = config_data["accounts"][acc_id]
    cfg["credential"] = credential.strip()
    cfg["chat_id"] = chat_id.strip()
    cfg["delay"] = max(2, int(delay or 15))
    cfg["loop"] = loop.lower() in ("1", "true", "on", "yes")

    if txt_file and txt_file.filename:
        raw_txt = (await txt_file.read()).decode("utf-8", errors="ignore")
        cfg["messages_text"] = raw_txt
    else:
        cfg["messages_text"] = messages_text

    if media_file and media_file.filename:
        fname = f"{acc_id}_{safe_filename(media_file.filename)}"
        dest = MEDIA_DIR / fname
        dest.write_bytes(await media_file.read())
        cfg["media_file"] = fname

    save_json(CONFIG_FILE, config_data)
    add_log(acc_id, "ayarlar kaydedildi")
    return JSONResponse({"ok": True, "config": cfg})

@app.post("/api/start/{acc_id}")
async def api_start(acc_id: str):
    await start_account(acc_id)
    return JSONResponse({"ok": True})

@app.post("/api/stop/{acc_id}")
async def api_stop(acc_id: str):
    await stop_account(acc_id)
    return JSONResponse({"ok": True})

@app.get("/", response_class=HTMLResponse)
async def index():
    return """<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>Burhan Mini-Bot</title>
  <style>
    :root { --bg:#120406; --card:#21070b; --border:#5a111c; --accent:#ff2a4b; --text:#ffeef1; --muted:#c48b94; }
    * { box-sizing:border-box; font-family:system-ui,-apple-system,sans-serif; }
    body { margin:0; padding:16px; background:radial-gradient(circle at top,#38070f,#120406 65%); color:var(--text); }
    h1 { margin:0 0 14px; font-size:22px; color:#ff5c77; text-shadow:0 0 14px rgba(255,42,75,.45); }
    .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(310px,1fr)); gap:14px; }
    .card { background:var(--card); border:1px solid var(--border); border-radius:14px; padding:14px; box-shadow:0 8px 24px rgba(0,0,0,.45); }
    .top { display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; }
    .badge { font-size:12px; padding:3px 9px; border-radius:999px; background:#3a0b12; border:1px solid var(--accent); }
    label { display:block; font-size:12px; color:var(--muted); margin-top:8px; margin-bottom:3px; }
    input, textarea { width:100%; background:#140407; color:var(--text); border:1px solid var(--border); border-radius:8px; padding:8px; font-size:13px; }
    textarea { min-height:76px; resize:vertical; }
    .row { display:flex; gap:8px; align-items:center; margin-top:10px; flex-wrap:wrap; }
    button { cursor:pointer; border:none; border-radius:8px; padding:8px 12px; font-weight:600; font-size:13px; }
    .btn-save { background:#591420; color:#fff; }
    .btn-start { background:#ff2a4b; color:#fff; }
    .btn-stop { background:#2a0a10; color:#ff9aa9; border:1px solid var(--border); }
    .check { display:flex; align-items:center; gap:8px; margin-top:10px; font-size:13px; }
    .check input { width:auto; }
    .preview { margin-top:8px; max-height:90px; border-radius:8px; display:none; }
    .logs { margin-top:16px; background:#0d0204; border:1px solid var(--border); border-radius:14px; padding:12px; }
    pre { margin:0; max-height:240px; overflow:auto; font-size:12px; color:#ffb8c3; white-space:pre-wrap; }
  </style>
</head>
<body>
  <h1>BURHAN MINI-BOT (Railway)</h1>
  <div id="cards" class="grid"></div>
  <div class="logs">
    <div style="font-size:13px;color:#ff6b82;margin-bottom:6px;">Canlı Log</div>
    <pre id="logbox"></pre>
  </div>
  <script>
    async function loadState() {
      const r = await fetch('/api/state');
      const d = await r.json();
      const wrap = document.getElementById('cards');
      if (!wrap.dataset.built) {
        wrap.innerHTML = d.defs.map(def => {
          const cfg = d.config.accounts[def.id] || {};
          const isBot = def.kind === 'bot';
          return `
            <div class="card" id="card-${def.id}">
              <div class="top">
                <strong>${def.label}</strong>
                <span class="badge" id="st-${def.id}">${d.status[def.id] || 'durdu'}</span>
              </div>
              <label>${isBot ? 'Bot Token' : 'StringSession'}</label>
              <input id="cred-${def.id}" type="password" value="${(cfg.credential||'').replace(/"/g,'&quot;')}" />
              <label>Chat ID (virgül/satır ile birden fazla)</label>
              <input id="chat-${def.id}" value="${(cfg.chat_id||'').replace(/"/g,'&quot;')}" />
              <label>Bekleme (sn)</label>
              <input id="delay-${def.id}" type="number" min="2" value="${cfg.delay || 15}" />
              <label>.txt Yükle</label>
              <input id="txtfile-${def.id}" type="file" accept=".txt,text/plain" />
              <label>Mesaj Listesi (her satır 1 mesaj)</label>
              <textarea id="msg-${def.id}">${cfg.messages_text || ''}</textarea>
              <label>Görselle Yanıt (PNG, JPG, WEBP, GIF...)</label>
              <input id="img-${def.id}" type="file" accept="image/*" />
              <img id="prev-${def.id}" class="preview" ${cfg.media_file ? `src="/media/${cfg.media_file}" style="display:block"` : ''} />
              <label class="check">
                <input id="loop-${def.id}" type="checkbox" ${cfg.loop !== false ? 'checked' : ''} />
                Döner Döngü (Açık / Kapalı)
              </label>
              <div class="row">
                <button class="btn-save" onclick="saveAcc('${def.id}')">Kaydet</button>
                <button class="btn-start" onclick="startAcc('${def.id}')">Başlat</button>
                <button class="btn-stop" onclick="stopAcc('${def.id}')">Durdur</button>
              </div>
            </div>`;
        }).join('');
        wrap.dataset.built = '1';
      }
      for (const def of d.defs) {
        const el = document.getElementById('st-' + def.id);
        if (el) el.textContent = d.status[def.id] || 'durdu';
      }
      const lb = document.getElementById('logbox');
      lb.textContent = (d.logs || []).join('\\n');
      lb.scrollTop = lb.scrollHeight;
    }
    async function saveAcc(id) {
      const fd = new FormData();
      fd.append('credential', document.getElementById('cred-' + id).value);
      fd.append('chat_id', document.getElementById('chat-' + id).value);
      fd.append('delay', document.getElementById('delay-' + id).value);
      fd.append('messages_text', document.getElementById('msg-' + id).value);
      fd.append('loop', document.getElementById('loop-' + id).checked ? 'true' : 'false');
      const tf = document.getElementById('txtfile-' + id).files[0];
      if (tf) fd.append('txt_file', tf);
      const mf = document.getElementById('img-' + id).files[0];
      if (mf) fd.append('media_file', mf);
      const r = await fetch('/api/save/' + id, { method: 'POST', body: fd });
      const res = await r.json();
      if (res.ok && res.config?.media_file) {
        const p = document.getElementById('prev-' + id);
        p.src = '/media/' + res.config.media_file + '?t=' + Date.now();
        p.style.display = 'block';
      }
      await loadState();
    }
    async function startAcc(id) { await saveAcc(id); await fetch('/api/start/' + id, { method: 'POST' }); await loadState(); }
    async function stopAcc(id) { await fetch('/api/stop/' + id, { method: 'POST' }); await loadState(); }
    loadState();
    setInterval(loadState, 3000);
  </script>
</body>
</html>"""

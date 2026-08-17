import os
import asyncio
import re
import datetime
import aiosqlite
import yaml
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

UDP_HOST = os.getenv("UDP_HOST", "0.0.0.0")
UDP_PORT = int(os.getenv("UDP_PORT", "5555"))
DB_PATH = os.getenv("DB_PATH", "/data/tags.db")
ANCHORS_CONFIG = os.getenv("ANCHORS_CONFIG", "/app/anchors.yml")

app = FastAPI(title="Anchor Multi-Tracker")

HEX_RE = re.compile(r"\b([0-9A-Fa-f]{6,32})\b")
ASCII_TAG_RE = re.compile(r"\bTAG[:= ]?([A-Za-z0-9_-]{3,64})\b")

def load_anchors():
    try:
        with open(ANCHORS_CONFIG, "r") as f:
            cfg = yaml.safe_load(f) or {}
            anchors = cfg.get("anchors", {})
            ip_map = {}
            for key, info in anchors.items():
                ip = str(info.get("ip"))
                ip_map[ip] = {"key": key, "label": info.get("label", key)}
            return anchors, ip_map
    except FileNotFoundError:
        return {}, {}

ANCHORS, IP_MAP = load_anchors()

class UDPProtocol(asyncio.DatagramProtocol):
    def __init__(self, queue):
        self.queue = queue
    def datagram_received(self, data, addr):
        self.queue.put_nowait((data, addr))

async def db_init():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS tags (
                id TEXT PRIMARY KEY,
                first_seen TEXT,
                last_seen TEXT,
                current_anchor TEXT,
                count INTEGER
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS sightings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tag_id TEXT,
                anchor TEXT,
                source_ip TEXT,
                ts TEXT
            )
        """)
        await db.commit()

async def process_loop(queue: asyncio.Queue):
    while True:
        data, addr = await queue.get()
        src_ip = addr[0]
        ts = datetime.datetime.utcnow().isoformat() + "Z"
        try:
            text = data.decode("utf-8", errors="replace")
        except Exception:
            text = repr(data)

        tags = set(m.group(1) for m in HEX_RE.finditer(text))
        tags |= set(m.group(1) for m in ASCII_TAG_RE.finditer(text))

        if not tags:
            candidate = text.strip()
            if candidate and len(candidate) <= 128:
                tags = {candidate}

        if not tags:
            continue

        if src_ip in IP_MAP:
            anchor_key = IP_MAP[src_ip]["key"]
        else:
            anchor_key = f"ip:{src_ip}"

        async with aiosqlite.connect(DB_PATH) as db:
            for tag in tags:
                cur = await db.execute("SELECT count FROM tags WHERE id = ?", (tag,))
                row = await cur.fetchone()
                if row is None:
                    await db.execute(
                        "INSERT INTO tags (id, first_seen, last_seen, current_anchor, count) VALUES (?, ?, ?, ?, ?)",
                        (tag, ts, ts, anchor_key, 1)
                    )
                else:
                    new_count = row[0] + 1
                    await db.execute(
                        "UPDATE tags SET last_seen = ?, current_anchor = ?, count = ? WHERE id = ?",
                        (ts, anchor_key, new_count, tag)
                    )
                await db.execute(
                    "INSERT INTO sightings (tag_id, anchor, source_ip, ts) VALUES (?, ?, ?, ?)",
                    (tag, anchor_key, src_ip, ts)
                )
            await db.commit()

@app.on_event("startup")
async def startup_event():
    await db_init()
    app.state.queue = asyncio.Queue()
    loop = asyncio.get_running_loop()
    transport, protocol = await loop.create_datagram_endpoint(
        lambda: UDPProtocol(app.state.queue), local_addr=(UDP_HOST, UDP_PORT)
    )
    app.state._udp_transport = transport
    app.state._proc_task = asyncio.create_task(process_loop(app.state.queue))
    if os.path.isdir("static"):
        app.mount("/", StaticFiles(directory="static", html=True), name="static")

@app.on_event("shutdown")
async def shutdown_event():
    if hasattr(app.state, "_udp_transport"):
        app.state._udp_transport.close()
    if hasattr(app.state, "_proc_task"):
        app.state._proc_task.cancel()

@app.get("/api/anchors")
async def api_anchors():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT current_anchor, COUNT(*) FROM tags GROUP BY current_anchor")
        rows = await cur.fetchall()
    counts = {r[0]: r[1] for r in rows}
    anchors_list = []
    for key, info in ANCHORS.items():
        anchors_list.append({
            "key": key,
            "label": info.get("label", key),
            "ip": info.get("ip"),
            "count": counts.get(key, 0)
        })
    for k, v in counts.items():
        if k not in ANCHORS:
            anchors_list.append({"key": k, "label": k, "ip": None, "count": v})
    return anchors_list

@app.get("/api/tags")
async def api_tags():
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT id, first_seen, last_seen, current_anchor, count FROM tags ORDER BY last_seen DESC LIMIT 1000")
        rows = await cur.fetchall()
    return [{"id": r[0], "first_seen": r[1], "last_seen": r[2], "current_anchor": r[3], "count": r[4]} for r in rows]

@app.get("/api/tags/{tag_id}")
async def api_tag(tag_id: str):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT id, first_seen, last_seen, current_anchor, count FROM tags WHERE id = ?", (tag_id,))
        row = await cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="tag not found")
    return {"id": row[0], "first_seen": row[1], "last_seen": row[2], "current_anchor": row[3], "count": row[4]}

@app.get("/api/sightings")
async def api_sightings(limit: int = 100):
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT tag_id, anchor, source_ip, ts FROM sightings ORDER BY id DESC LIMIT ?", (limit,))
        rows = await cur.fetchall()
    return [{"tag_id": r[0], "anchor": r[1], "source_ip": r[2], "ts": r[3]} for r in rows]

@app.post("/api/clear")
async def api_clear():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM tags")
        await db.execute("DELETE FROM sightings")
        await db.commit()
    return {"status": "ok"}

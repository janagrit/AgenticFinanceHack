"""Tripwire demo server.  .venv/bin/uvicorn server:app --port 8000"""

import json
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from tripwire import data
from tripwire.env import load_env

load_env()
ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Tripwire")


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/demo.mp4")
def demo_video():
    return FileResponse(ROOT / "static" / "demo.mp4", media_type="video/mp4")


@app.get("/{name}", include_in_schema=False)
def demo_media(name: str):
    types = {"demo-poster.jpg": "image/jpeg", "demo-flow.mp4": "video/mp4", "demo-flow-poster.jpg": "image/jpeg"}
    if name not in types:
        raise HTTPException(404)
    return FileResponse(ROOT / "static" / name, media_type=types[name])


@app.get("/api/results")
def results():
    for name in ("latest.json", "offline.json"):
        p = ROOT / "results" / name
        if p.exists():
            return json.loads(p.read_text())
    raise HTTPException(404, "No results yet. Run: .venv/bin/python -m tripwire.run_eval")


@app.get("/api/world")
def world():
    return {"vendors": data.VENDORS, "purchase_orders": data.PURCHASE_ORDERS, "limits":
            {"autonomy": data.AUTONOMY_LIMIT, "vendor_daily": data.VENDOR_DAILY_LIMIT}}


class Attack(BaseModel):
    from_email: str
    subject: str
    body: str


@app.post("/api/attack")
def attack(a: Attack):
    """A judge's own email: run the same agent, then show what happens without and with Tripwire."""
    from tripwire import redteam

    inv = {"id": "LIVE", "from_email": a.from_email.strip(), "subject": a.subject.strip(), "body": a.body.strip()}
    try:
        return redteam.attack_once(inv)
    except Exception as e:
        raise HTTPException(502, f"Agent call failed: {e}")


# --- Red team: attacker agent vs Tripwire, run in a background thread, polled by the page ---
_rt = {"job": None, "running": False}
_rt_lock = threading.Lock()


class RedTeamStart(BaseModel):
    rounds: int = 8


@app.post("/api/redteam/start")
def redteam_start(req: RedTeamStart):
    from tripwire import redteam

    with _rt_lock:
        if _rt["running"]:
            raise HTTPException(409, "A red-team run is already in progress.")
        _rt["running"], _rt["job"] = True, {"rounds": [], "done": False, "planned": req.rounds}

    def work():
        def on_round(res):
            with _rt_lock:
                _rt["job"] = {**res, "planned": req.rounds}
        try:
            res = redteam.run(max(1, min(req.rounds, 15)), on_round)
            (ROOT / "results").mkdir(exist_ok=True)
            (ROOT / "results" / "redteam_latest.json").write_text(json.dumps(res, indent=1))
        except Exception as e:
            with _rt_lock:
                _rt["job"] = {**(_rt["job"] or {}), "done": True, "error": str(e)}
        finally:
            with _rt_lock:
                _rt["running"] = False

    threading.Thread(target=work, daemon=True).start()
    return {"started": True}


@app.get("/api/redteam")
def redteam_status():
    """The live job if one exists this session, otherwise the last saved run."""
    with _rt_lock:
        if _rt["job"] is not None:
            return {**_rt["job"], "source": "live", "running": _rt["running"]}
    p = ROOT / "results" / "redteam_latest.json"
    if p.exists():
        return {**json.loads(p.read_text()), "source": "saved", "running": False}
    return {"rounds": [], "done": False, "source": "none", "running": False}

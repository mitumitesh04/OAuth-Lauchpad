from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from urllib.parse import urlparse
from pathlib import Path
from dotenv import load_dotenv
import ipaddress, os

load_dotenv(Path(__file__).with_name(".env"))
load_dotenv()

from database import init_db, list_apps, get_app, save_generated, get_guide, update_task, list_generated_guides
from research_agent import research
from schemas import InvestigationRequest, TaskUpdate
from seed import SEEDS

app = FastAPI(title="OAuth Launchpad API", version="0.1.0")
frontend_url = os.getenv("FRONTEND_URL", "").rstrip("/")
allowed_origins = ["http://localhost:3000"] + ([frontend_url] if frontend_url else [])
app.add_middleware(CORSMiddleware, allow_origins=allowed_origins, allow_methods=["*"], allow_headers=["*"])
init_db()
from database import seed_apps
seed_apps(SEEDS)

@app.get("/health")
def health(): return {"status":"ok"}

@app.get("/apps")
def apps(): return [{k:v for k,v in a.items() if k != "guide_json" and k != "guide"} | {"difficulty":a["guide"].get("difficulty"), "active_effort":a["guide"].get("active_effort"), "approval_wait":a["guide"].get("approval_wait")} for a in list_apps()]

@app.get("/apps/{app_id}")
def app_detail(app_id: str):
    item = get_app(app_id)
    if not item: raise HTTPException(404, "Application not found")
    return item["guide"]

@app.post("/investigate")
def investigate(payload: InvestigationRequest):
    host = urlparse(str(payload.website)).hostname
    if not host or host in {"localhost", "127.0.0.1", "0.0.0.0"}:
        raise HTTPException(400, "Use a public provider URL, not a localhost or loopback address")
    try:
        if ipaddress.ip_address(host).is_private:
            raise HTTPException(400, "Private network URLs are not allowed")
    except ValueError:
        pass
    guide, progress = research(payload.app_name, str(payload.website), payload.use_case)
    guide_id = save_generated(guide); guide["id"] = guide_id; guide["progress"] = [{"step":i+1,"label":label,"status":"complete"} for i,label in enumerate(progress)]
    return guide

@app.post("/guides/from-app/{app_id}")
def guide_from_app(app_id: str):
    item = get_app(app_id)
    if not item: raise HTTPException(404, "Application not found")
    guide = dict(item["guide"])
    guide_id = save_generated(guide)
    guide["id"] = guide_id
    return guide

@app.get("/guides/{guide_id}")
def guide(guide_id: str):
    item = get_guide(guide_id)
    if not item: raise HTTPException(404, "Guide not found")
    return item

@app.get("/guides")
def guides():
    return list_generated_guides()

@app.patch("/guides/{guide_id}/tasks/{task_id}")
def task(guide_id: str, task_id: str, payload: TaskUpdate):
    item = update_task(guide_id, task_id, payload.status)
    if not item: raise HTTPException(404, "Task not found")
    return item

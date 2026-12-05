import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))
load_dotenv()

DB_PATH = Path(os.getenv("DATABASE_PATH", Path(__file__).parent / "oauth_launchpad.db"))

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def now():
    return datetime.now(timezone.utc).isoformat()

def init_db():
    conn = db()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS apps (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, website TEXT NOT NULL, logo_url TEXT,
      guide_json TEXT NOT NULL, last_researched_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS generated_guides (
      id TEXT PRIMARY KEY, app_name TEXT NOT NULL, website TEXT NOT NULL,
      guide_json TEXT NOT NULL, sources TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS guide_tasks (
      id TEXT PRIMARY KEY, guide_id TEXT NOT NULL, title TEXT NOT NULL,
      instructions TEXT NOT NULL, status TEXT NOT NULL, task_type TEXT NOT NULL,
      FOREIGN KEY (guide_id) REFERENCES generated_guides(id)
    );
    """)
    conn.commit(); conn.close()

def seed_apps(seed_data):
    conn = db()
    for guide in seed_data:
        conn.execute("INSERT INTO apps (id,name,website,logo_url,guide_json,last_researched_at) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, website=excluded.website, logo_url=excluded.logo_url, guide_json=excluded.guide_json, last_researched_at=excluded.last_researched_at", (
            guide["id"], guide.get("name", guide["app_name"]), guide["website"], guide.get("logo_url", ""),
            json.dumps(guide), guide.get("last_researched_at", now())))
    conn.commit(); conn.close()

def list_apps():
    conn = db(); rows = conn.execute("SELECT id,name,website,logo_url,last_researched_at,guide_json FROM apps ORDER BY name").fetchall(); conn.close()
    return [{**dict(r), "guide": json.loads(r["guide_json"])} for r in rows]

def get_app(app_id):
    conn = db(); row = conn.execute("SELECT * FROM apps WHERE id=?", (app_id,)).fetchone(); conn.close()
    return None if not row else {**dict(row), "guide": json.loads(row["guide_json"])}

def save_generated(guide):
    guide_id = str(uuid.uuid4())
    if not guide.get("setup_steps"):
        guide["setup_steps"]=[{"title":"Confirm provider OAuth requirements","instructions":"Review the linked provider documentation and confirm registration, redirect URI, credential, scope and approval requirements before implementation.","source_url":guide.get("website",""),"human_required":True}]
    conn = db()
    conn.execute("INSERT INTO generated_guides VALUES (?, ?, ?, ?, ?, ?)", (guide_id, guide["app_name"], guide["website"], json.dumps(guide), json.dumps(guide.get("sources", [])), now()))
    for task in guide.get("setup_steps", []):
        instructions = task.get("instructions", task.get("explanation", ""))
        conn.execute("INSERT INTO guide_tasks VALUES (?, ?, ?, ?, ?, ?)", (str(uuid.uuid4()), guide_id, task["title"], instructions, "pending", "developer" if task.get("human_required", True) else "agent"))
    conn.commit(); conn.close(); return guide_id

def get_guide(guide_id):
    conn = db(); row = conn.execute("SELECT * FROM generated_guides WHERE id=?", (guide_id,)).fetchone()
    if not row: return None
    guide = json.loads(row["guide_json"])
    tasks = conn.execute("SELECT * FROM guide_tasks WHERE guide_id=?", (guide_id,)).fetchall()
    if not tasks:
        steps=guide.get("setup_steps") or guide.get("checklist") or [{"title":"Confirm provider OAuth requirements","instructions":"Review the provider documentation before starting implementation."}]
        for step in steps:
            title=step.get("title","Review provider setup") if isinstance(step,dict) else str(step)
            instructions=(step.get("instructions") or step.get("explanation") or "Review this provider-specific setup requirement.") if isinstance(step,dict) else str(step)
            conn.execute("INSERT INTO guide_tasks VALUES (?, ?, ?, ?, ?, ?)",(str(uuid.uuid4()),guide_id,title,instructions,"pending","developer"))
        conn.commit(); tasks=conn.execute("SELECT * FROM guide_tasks WHERE guide_id=?", (guide_id,)).fetchall()
    conn.close()
    for field in ["prerequisites", "oauth_configuration", "scopes", "setup_steps", "blockers", "testing_steps", "sources", "uncertainties"]:
        if field in guide and not isinstance(guide[field], (list, dict)):
            guide[field] = []
    if not isinstance(guide.get("testing_steps"), list): guide["testing_steps"] = []
    if not isinstance(guide.get("blockers"), list): guide["blockers"] = []
    if not isinstance(guide.get("sources"), list): guide["sources"] = []
    guide["id"] = guide_id; guide["tasks"] = [dict(t) for t in tasks]; return guide

def list_generated_guides():
    conn = db()
    rows = conn.execute("SELECT id, app_name, guide_json FROM generated_guides ORDER BY created_at DESC").fetchall()
    output=[]
    for row in rows:
        guide=json.loads(row["guide_json"])
        tasks=conn.execute("SELECT status FROM guide_tasks WHERE guide_id=?", (row["id"],)).fetchall()
        total=len(tasks); complete=sum(1 for task in tasks if task["status"] == "complete")
        output.append({"id":row["id"],"app_name":row["app_name"],"provider":guide.get("provider","Unknown"),"status":guide.get("status","researched"),"completed_tasks":complete,"total_tasks":total})
    conn.close()
    return output

def update_task(guide_id, task_id, status):
    conn = db(); cur = conn.execute("UPDATE guide_tasks SET status=? WHERE guide_id=? AND id=?", (status, guide_id, task_id)); conn.commit(); row = conn.execute("SELECT * FROM guide_tasks WHERE guide_id=? AND id=?", (guide_id, task_id)).fetchone(); conn.close()
    return dict(row) if cur.rowcount and row else None

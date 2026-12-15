import sqlite3, uuid
from datetime import datetime, timezone, timedelta
from fastapi import FastAPI, HTTPException

DB = "usage.db"
MAX_TOKENS_PER_RUN = 1000
MAX_STEPS = 15
MAX_RUNS_PER_USER_PER_HOUR = 5
COST_PER_1K_TOKENS = 0.002
DAILY_ALERT_THRESHOLD = 0.05
app = FastAPI(title="Agent cost controls")

def db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS runs(
          run_id TEXT PRIMARY KEY,user_id TEXT,created_at TEXT,tokens INTEGER,
          steps INTEGER,cost REAL,status TEXT)""")

def start_run(user_id):
    now=datetime.now(timezone.utc)
    since=(now-timedelta(hours=1)).isoformat()
    with db() as c:
        count=c.execute("SELECT COUNT(*) FROM runs WHERE user_id=? AND created_at>=?",
                        (user_id,since)).fetchone()[0]
        if count >= MAX_RUNS_PER_USER_PER_HOUR:
            raise HTTPException(429, "Hourly run limit exceeded (maximum 5 runs per user)")
        run_id=str(uuid.uuid4())
        c.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?)",
                  (run_id,user_id,now.isoformat(),0,0,0.0,"RUNNING"))
    return run_id

def record_step(run_id, tokens=0):
    with db() as c:
        row=c.execute("SELECT * FROM runs WHERE run_id=?",(run_id,)).fetchone()
        if not row: raise ValueError("Unknown run")
        if row["status"] != "RUNNING":
            return False
        next_steps=row["steps"]+1; next_tokens=row["tokens"]+tokens
        if next_steps > MAX_STEPS:
            c.execute("UPDATE runs SET status='budget_exceeded' WHERE run_id=?",(run_id,))
            return False
        if next_tokens > MAX_TOKENS_PER_RUN:
            c.execute("UPDATE runs SET status='budget_exceeded' WHERE run_id=?",(run_id,))
            return False
        cost=next_tokens/1000*COST_PER_1K_TOKENS
        c.execute("UPDATE runs SET steps=?,tokens=?,cost=? WHERE run_id=?",
                  (next_steps,next_tokens,cost,run_id))
        return True

def finish_run(run_id, status="COMPLETED"):
    with db() as c: c.execute("UPDATE runs SET status=? WHERE run_id=?",(status,run_id))

@app.on_event("startup")
def startup(): init_db()

@app.post("/runs")
def create_run(user_id: str):
    return {"run_id": start_run(user_id)}

@app.post("/runs/{run_id}/cancel")
def cancel_run(run_id: str):
    with db() as c:
        row=c.execute("SELECT status FROM runs WHERE run_id=?",(run_id,)).fetchone()
        if not row: raise HTTPException(404, "Run not found")
        if row["status"] != "RUNNING":
            raise HTTPException(409, "Run is not currently running")
        c.execute("UPDATE runs SET status='CANCELLED' WHERE run_id=?",(run_id,))
    return {"run_id":run_id,"status":"CANCELLED"}

@app.get("/usage")
def usage(user_id: str | None = None):
    with db() as c:
        if user_id:
            rows=c.execute("SELECT * FROM runs WHERE user_id=? ORDER BY created_at",(user_id,)).fetchall()
        else:
            rows=c.execute("SELECT * FROM runs ORDER BY created_at").fetchall()
    data=[dict(r) for r in rows]
    return {"runs":data,"total_cost":round(sum(r["cost"] for r in data),6)}

def runaway_demo():
    init_db()
    run_id=start_run("demo-user")
    step=0
    while True:
        step += 1
        if not record_step(run_id, tokens=10):
            break
        # Simulated tool always requests another call.
    finish_run(run_id, "budget_exceeded")
    print(f"Runaway loop stopped at step {step-1} (budget_exceeded)")

def daily_cost_alert():
    today=datetime.now(timezone.utc).date().isoformat()
    with db() as c:
        total=c.execute("SELECT COALESCE(SUM(cost),0) FROM runs WHERE substr(created_at,1,10)=?",
                        (today,)).fetchone()[0]
    if total > DAILY_ALERT_THRESHOLD:
        print(f"DAILY COST ALERT: ${total:.4f} exceeds ${DAILY_ALERT_THRESHOLD:.2f}")
    else:
        print(f"Daily cost ${total:.4f}; threshold ${DAILY_ALERT_THRESHOLD:.2f}")

if __name__ == "__main__":
    runaway_demo()
    daily_cost_alert()

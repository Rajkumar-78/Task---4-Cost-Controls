import os, pytest
from fastapi.testclient import TestClient
import main

def setup_function():
    if os.path.exists(main.DB): os.remove(main.DB)
    main.init_db()

def test_hourly_limit_returns_429():
    for _ in range(5): main.start_run("user-a")
    with pytest.raises(main.HTTPException) as exc:
        main.start_run("user-a")
    assert exc.value.status_code == 429
    assert "Hourly run limit" in exc.value.detail

def test_runaway_stops_at_step_limit():
    run=main.start_run("loop-user")
    for _ in range(main.MAX_STEPS):
        assert main.record_step(run, tokens=1) is True
    assert main.record_step(run, tokens=1) is False
    row=main.db().execute("SELECT status,steps FROM runs WHERE run_id=?",(run,)).fetchone()
    assert row["status"] == "budget_exceeded"
    assert row["steps"] == 15

def test_token_limit_stops_run():
    run=main.start_run("token-user")
    assert main.record_step(run, tokens=main.MAX_TOKENS_PER_RUN) is True
    assert main.record_step(run, tokens=1) is False

def test_usage_reports_cost():
    run=main.start_run("cost-user")
    main.record_step(run, tokens=500)
    result=main.usage("cost-user")
    assert result["total_cost"] > 0


def test_kill_switch_cancels_running_agent():
    run=main.start_run("kill-user")
    response=main.cancel_run(run)
    assert response["status"] == "CANCELLED"
    assert main.record_step(run, tokens=1) is False

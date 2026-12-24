import time

import pytest
from pydantic import BaseModel

from ecosystem.core import approvals, db, llm, tasks, usage


class Verdict(BaseModel):
    label: str
    reasons: list[str]


def test_settings_roundtrip():
    assert db.get_setting("missing", 7) == 7
    db.set_setting("k", {"a": 1})
    db.set_setting("k", {"a": 2})
    assert db.get_setting("k") == {"a": 2}


def test_cost_uses_serving_model_rate():
    tokens = {"input_tokens": 1_000_000, "output_tokens": 100_000}
    assert usage.cost_usd("claude-fable-5-2", "claude-fable-5-2", tokens) == (12.0, False)
    # Served by a cheaper fallback model: billed at that model's rate.
    assert usage.cost_usd("claude-fable-5-2", "claude-opus-4-8", tokens) == (7.5, False)
    # Unknown serving model: requested model's rate, flagged approximate.
    assert usage.cost_usd("claude-fable-5-2", "some-new-model", tokens) == (12.0, True)


def test_run_without_credentials_is_a_clear_error():
    with pytest.raises(llm.LLMUnavailable, match="ANTHROPIC_API_KEY"):
        llm.run("education", "sys", "hi")
    assert usage.month_spend() == 0


def test_run_routes_logs_and_parses(fake_client):
    client = fake_client(text='{"label": "Consider", "reasons": ["a", "b"]}')
    result = llm.run("decision_report", "sys", "question", schema=Verdict, client=client)

    assert result.data == {"label": "Consider", "reasons": ["a", "b"]}
    sent = client.requests[0]
    assert sent["model"] == "claude-fable-5-2"
    assert sent["output_config"]["effort"] == "high"
    assert sent["fallbacks"] == "default" and sent["betas"] == [llm.FALLBACK_BETA]
    fmt = sent["output_config"]["format"]["schema"]
    assert fmt["additionalProperties"] is False and fmt["required"] == ["label", "reasons"]
    assert "thinking" not in sent and "temperature" not in sent

    # 1000 input at $8/M + 500 output at $40/M
    assert result.cost_usd == pytest.approx(0.028)
    assert usage.month_spend() == pytest.approx(0.028)


def test_budget_blocks_before_sending_and_approval_unblocks(fake_client):
    db.set_setting("monthly_budget_usd", 0.5)  # decision_report is estimated at $0.60
    client = fake_client(text="hello")
    with pytest.raises(llm.BudgetExceeded):
        llm.run("decision_report", "sys", "q", client=client)
    assert client.requests == []

    approval_id = usage.request_budget_increase(1.0)
    assert usage.request_budget_increase(1.0) == approval_id  # identical pending request is reused
    assert usage.budget_status()["cap_usd"] == 0.5  # nothing changes until approved
    approvals.decide(approval_id, approve=True)
    assert usage.budget_status()["cap_usd"] == 1.5
    assert llm.run("decision_report", "sys", "q", client=client).text == "hello"


def test_rejected_approval_does_nothing():
    approval_id = usage.request_budget_increase(2.0)
    assert approvals.decide(approval_id, approve=False)["status"] == "rejected"
    assert usage.budget_status()["extra_approved_usd"] == 0
    with pytest.raises(ValueError, match="already rejected"):
        approvals.decide(approval_id, approve=True)


def test_refusal_truncation_and_bad_json_raise(fake_client):
    with pytest.raises(llm.LLMError, match="declined"):
        llm.run("education", "s", "q", client=fake_client(stop_reason="refusal"))
    with pytest.raises(llm.LLMError, match="cut off"):
        llm.run("education", "s", "q", client=fake_client(stop_reason="max_tokens"))
    with pytest.raises(llm.LLMError, match="expected report structure"):
        llm.run("education", "s", "q", schema=Verdict, client=fake_client(text='{"label": 1}'))


def test_api_errors_are_logged_without_cost(fake_client):
    import anthropic
    import httpx2

    error = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))
    with pytest.raises(llm.LLMError, match="Could not reach"):
        llm.run("education", "s", "q", client=fake_client(raises=error))
    call = db.one("SELECT * FROM llm_calls")
    assert call["error"] and call["cost_usd"] == 0


def _wait(task_id):
    for _ in range(100):
        task = tasks.get(task_id)
        if task["status"] in ("done", "failed"):
            return task
        time.sleep(0.05)
    raise AssertionError("task did not finish")


def test_tasks_record_results_and_failures():
    ok = _wait(tasks.submit("finance", "demo", "works", {"x": 2}, lambda p: {"double": p["x"] * 2}))
    assert ok["status"] == "done" and ok["result"] == {"double": 4}

    def boom(_):
        raise llm.LLMError("no key")

    failed = _wait(tasks.submit("finance", "demo", "fails", {}, boom))
    assert failed["status"] == "failed" and failed["error"] == "no key"


def test_interrupted_tasks_are_marked_failed():
    db.execute("INSERT INTO tasks (agent, kind, title, status, created_at) VALUES ('f', 'k', 't', 'running', 'x')")
    tasks.recover_interrupted()
    assert tasks.list_tasks()[0]["status"] == "failed"

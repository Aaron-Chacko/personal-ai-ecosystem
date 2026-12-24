import time
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from ecosystem.api.main import app
from ecosystem.core import llm
from ecosystem.finance import advisor, mf_data, risk


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def add_budget(client):
    for name, essential, amount in [("Rent", True, 9000), ("Food", True, 5000), ("Fun", False, 2000)]:
        assert client.post("/finance/expenses", json={"name": name, "essential": essential,
                                                      "monthly_amount": amount}).status_code == 200


def wait_for(client, task_id):
    for _ in range(100):
        task = client.get(f"/tasks/{task_id}").json()
        if task["status"] in ("done", "failed"):
            return task
        time.sleep(0.05)
    raise AssertionError("task did not finish")


def test_profile_health_risk_instruments_flow(client):
    assert client.get("/finance/health").json()["stage"] == "no_data"
    add_budget(client)
    profile = client.get("/finance/profile").json()
    profile.update(emergency_savings=70000, income_stability="stable", dependants=0)
    assert client.put("/finance/profile", json=profile).status_code == 200

    health = client.get("/finance/health").json()
    assert health["stage"] == "funded" and health["surplus"]["low"] == 34000

    assert client.get("/finance/instruments").json()["items"][8]["suitability"]["rating"] == "needs_info"
    answers = {q["id"]: 2 for q in client.get("/finance/risk/questions").json()}
    assert client.post("/finance/risk", json={"answers": answers}).json()["overall"] == "moderate"
    index_fund = next(i for i in client.get("/finance/instruments").json()["items"] if i["key"] == "index_fund")
    assert index_fund["suitability"]["rating"] == "now"

    assert client.post("/finance/risk", json={"answers": {"c_income": 9}}).status_code == 422
    assert client.put("/finance/profile", json={**profile, "income_max": 1}).status_code == 422
    snapshot = client.post("/finance/snapshots").json()
    assert client.get("/finance/snapshots").json() == [snapshot]


def test_reset_goes_through_approval(client):
    add_budget(client)
    approval_id = client.post("/finance/reset-request").json()["approval_id"]
    assert client.get("/system/status").json()["pending_approvals"] == 1
    assert len(client.get("/finance/budget").json()["expenses"]) == 3
    assert client.post(f"/approvals/{approval_id}", json={"approve": True}).json()["status"] == "approved"
    assert client.get("/finance/budget").json()["expenses"] == []
    assert client.post(f"/approvals/{approval_id}", json={"approve": True}).status_code == 422
    assert client.post("/approvals/999", json={"approve": True}).status_code == 404


def test_model_endpoints_without_key_fail_clearly_but_preview_works(client):
    add_budget(client)
    body = {"question": "Where should I put Rs 2,000 a month?"}
    for path in ("/finance/decisions", "/finance/learn"):
        response = client.post(path, json=body)
        assert response.status_code == 503 and "ANTHROPIC_API_KEY" in response.json()["detail"]
    assert client.get("/tasks").json() == []
    preview = client.post("/finance/decisions/preview", json=body).json()
    assert preview["financial_health"]["stage"] == "starter"
    assert preview["risk_profile"].startswith("Undetermined")
    status = client.get("/system/status").json()
    assert status["backend"] == "api" and "ANTHROPIC_API_KEY" in status["model_problem"]


REPORT = {
    "headline": "Build the emergency fund first", "priority_now": "Save one month of expenses",
    "options": [{"name": "Nifty 50 index fund", "verdict": "Consider", "suggested_allocation": "None for now",
                 "horizon": "Long", "risk": "High", "liquidity": "2-3 days", "valuation": "Not assessed",
                 "tax": "See notes", "rationale": "Suitable later", "exit_conditions": ["Income stops"]}],
    "alternatives": [], "facts": [], "assumptions": [], "estimates": [], "missing_information": [], "education": [],
}
LESSON = {"answer_markdown": "An expense ratio is...", "concepts_covered": ["expense ratio"],
          "check_your_understanding": "?", "suggested_next_topics": ["tracking error"]}


def test_decision_and_lesson_tasks_with_a_stubbed_model(client, monkeypatch):
    add_budget(client)
    seen = {}

    def fake_run(task, system, user, schema=None, client=None):
        seen[task] = user
        data = REPORT if task == "decision_report" else LESSON
        return llm.LLMResult("", schema.model_validate(data).model_dump(), "stub-model", 0.5, 10, 10)

    monkeypatch.setattr(llm, "unavailable_reason", lambda: None)
    monkeypatch.setattr(llm, "run", fake_run)

    task_id = client.post("/finance/decisions", json={"question": "Index fund or FD?"}).json()["task_id"]
    task = wait_for(client, task_id)
    assert task["status"] == "done", task["error"]
    assert task["result"]["report"]["options"][0]["verdict"] == "Consider"
    assert task["result"]["evidence"]["financial_health"]["stage"] == "starter"
    assert task["result"]["disclaimer"] == advisor.DISCLAIMER
    assert '"stage": "starter"' in seen["decision_report"]

    task = wait_for(client, client.post("/finance/learn", json={"question": "What is an expense ratio?"}).json()["task_id"])
    assert task["status"] == "done", task["error"]
    assert client.get("/finance/learn/log").json()[0]["concepts"] == ["expense ratio"]
    # The next lesson is told what has been covered already.
    wait_for(client, client.post("/finance/learn", json={"question": "And tracking error?"}).json()["task_id"])
    assert "Concepts already covered: expense ratio" in seen["education"]


class FakeResponse:
    def __init__(self, text="", data=None):
        self.content, self._data = text.encode(), data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def fake_market(monkeypatch):
    end = date(2026, 11, 13)
    rows = [f"{100000 + i};-;-;Filler Fund {i};Direct Plan;Growth Option;10.0;13-Nov-2026" for i in range(1000)]
    rows.append("120716;INF1;-;UTI Nifty 50 Index Fund;Direct Plan;Growth Option;200.0000;13-Nov-2026")
    rows.append("122639;INF2;-;Parag Parikh Flexi Cap Fund;Direct Plan;Growth Option;150.0000;13-Nov-2026")
    navall = ("Open Ended Schemes(Equity)\n\nTest AMC\n\n" + "\n".join(rows) +
              "\n\nOpen Ended Schemes(Other Scheme - Gold ETF)\n\nTest AMC\n\n"
              "113049;INF3;-;Test Gold ETF;;;60.0000;13-Nov-2026\n"
              "113050;INF4;-;Test Gold Fund;Regular Plan;Growth;20.0000;13-Nov-2026")

    def history(final, days):
        return {"data": [{"date": (end - timedelta(days=d)).strftime("%d-%m-%Y"),
                          "nav": f"{final * (1 - d / (days * 2)):.4f}"} for d in range(days)]}

    def fake_get(url, **kwargs):
        if url == mf_data.AMFI_URL:
            return FakeResponse(text=navall)
        return FakeResponse(data=history(200.0, 2200) if url.endswith("120716") else history(150.0, 800))

    monkeypatch.setattr(mf_data.httpx, "get", fake_get)


def test_mutual_fund_flow(client, monkeypatch):
    fake_market(monkeypatch)
    assert client.get("/finance/mf/watchlist").json() == []
    assert client.post("/finance/mf/watchlist/120716").status_code == 502  # scheme list not loaded yet
    assert client.post("/finance/mf/refresh").json()["count"] == 1004
    assert [s["code"] for s in client.get("/finance/mf/search", params={"q": "nifty uti"}).json()] == [120716]
    # Default search keeps Direct/Growth and plan-less ETFs, and hides Regular plans.
    assert [s["code"] for s in client.get("/finance/mf/search", params={"q": "gold"}).json()] == [113049]
    assert len(client.get("/finance/mf/search", params={"q": "gold", "all_plans": True}).json()) == 2

    for code in (120716, 122639):
        added = client.post(f"/finance/mf/watchlist/{code}").json()
        assert added["crosscheck"].startswith("Matches AMFI")
    client.put("/finance/mf/watchlist/120716/expense-ratio",
               json={"ratio_pct": 0.2, "source": "Factsheet", "as_of": "2026-10-31"})

    fund = client.get("/finance/mf/120716/metrics", params={"sip_amount": 1000}).json()
    assert fund["expense_ratio"] == {"pct": 0.2, "source": "Factsheet", "as_of": "2026-10-31"}
    assert fund["metrics"]["history_end"] == "2026-11-13" and fund["metrics"]["trailing_cagr_pct"]["5y"] > 0
    assert fund["sip_history"][0]["instalments"] == 36
    assert client.get("/finance/mf/122639/metrics").json()["expense_ratio"].startswith("Not recorded")

    comparison = client.post("/finance/mf/compare", json={"codes": [120716, 122639]}).json()
    assert comparison["years"] == 2.2 and len(comparison["funds"]) == 2

    preview = client.post("/finance/decisions/preview",
                          json={"question": "Which of these two?", "fund_codes": [120716, 122639]}).json()
    assert len(preview["funds"]) == 2 and "fund_comparison" in preview

    client.delete("/finance/mf/watchlist/122639")
    assert client.get("/finance/mf/122639/metrics").status_code == 502


def test_lagging_mirror_is_topped_up_with_the_official_nav(client, monkeypatch):
    fake_market(monkeypatch)
    client.post("/finance/mf/refresh")
    lagging = {"data": [{"date": "12-11-2026", "nav": "199.0"}, {"date": "11-11-2026", "nav": "198.0"}]}
    monkeypatch.setattr(mf_data.httpx, "get", lambda url, **kw: FakeResponse(data=lagging))
    added = client.post("/finance/mf/watchlist/120716").json()
    assert added["points"] == 3 and "was appended" in added["crosscheck"]
    assert client.get("/finance/mf/120716/nav").json()[-1] == {"date": "2026-11-13", "nav": 200.0}


def test_stock_flow(client):
    stock_id = client.post("/finance/stocks", json={"symbol": "demo", "name": "Demo Ltd", "price": 100,
                                                    "shares_cr": 10, "source": "FY2025 annual report"}).json()["id"]
    assert client.post(f"/finance/stocks/{stock_id}/valuation", json={}).status_code == 422  # no financials yet
    csv = client.get("/finance/stocks/template").text.splitlines()[0] + (
        "\nFY2024,500,100,80,10,50,60,20,100,50,400,50\nFY2025,600,132,110,10,75,70,30,100,60,460,60\n")
    assert client.put(f"/finance/stocks/{stock_id}/financials", json={"csv": csv}).json() == {"saved_years": 2}

    dcf = {"growth_pct": 8, "years": 5, "terminal_growth_pct": 4, "discount_rate_pct": 12}
    out = client.post(f"/finance/stocks/{stock_id}/valuation",
                      json={"dcf": dcf, "peers": [{"name": "A", "pe": 10}, {"name": "B", "pe": 20}]}).json()
    assert out["ratios"]["valuation"]["pe"] == 13.33
    assert out["dcf"]["value_per_share"] > 0 and out["dcf"]["implied_growth_pct"] is not None
    assert out["comparables"]["pe"]["peer_median"] == 15

    bad = client.post(f"/finance/stocks/{stock_id}/valuation", json={"dcf": {**dcf, "discount_rate_pct": 3}}).json()
    assert "higher than terminal growth" in bad["dcf"]["not_computed"]
    assert client.get("/finance/stocks/999").status_code == 404
    client.delete(f"/finance/stocks/{stock_id}")
    assert client.get("/finance/stocks").json() == []


def test_budget_setting(client):
    assert client.get("/system/status").json()["budget"]["cap_usd"] == 5.0
    assert client.put("/system/budget", json={"monthly_budget_usd": 8}).json()["cap_usd"] == 8
    assert risk.latest() is None

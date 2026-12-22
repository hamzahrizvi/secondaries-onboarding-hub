"""LLM mapping suggester against a fake OpenAI-compatible endpoint (httpx.MockTransport, no network)."""
import functools
import json

import httpx

from conftest import GOOD, HEAD, csv_bytes, upload
from hub import ingest

TARGETS = dict(zip(HEAD, ingest.REQUIRED))
SAMPLE = [dict(zip(HEAD, GOOD))]


def reply(content: str, seen: list | None = None):
    def handler(request: httpx.Request):
        if seen is not None:
            seen.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}]})
    return httpx.MockTransport(handler)


def ask(transport):
    return ingest.llm_suggest("k", "https://llm.test/v1", "m", HEAD, SAMPLE, transport=transport)


def answer(mapping=TARGETS, **extra):
    return json.dumps({"mapping": mapping, "date_format": "%Y-%m-%d", "decimal": ".", **extra})


def test_good_json_and_what_is_sent():
    seen = []
    s = ask(reply(answer(), seen))
    assert s == {"mapping": TARGETS, "date_format": "%Y-%m-%d", "decimal": ".", "suggested_by": "llm"}
    req = seen[0]
    assert str(req.url) == "https://llm.test/v1/chat/completions" and req.headers["authorization"] == "Bearer k"
    body = json.loads(req.content)
    assert body["model"] == "m" and body["response_format"] == {"type": "json_object"}
    prompt = body["messages"][-1]["content"]
    assert all(h in prompt for h in HEAD) and "LP One" in prompt


def test_only_three_sample_rows_leave_the_app():
    seen = []
    rows = [dict(zip(HEAD, [f"Fund {i}"] + GOOD[1:])) for i in range(10)]
    ingest.llm_suggest("k", "https://llm.test/v1", "m", HEAD, rows, transport=reply(answer(), seen))
    prompt = json.loads(seen[0].content)["messages"][-1]["content"]
    assert "Fund 2" in prompt and "Fund 3" not in prompt


def test_json_in_code_fence():
    assert ask(reply("```json\n" + answer() + "\n```"))["mapping"] == TARGETS
    assert ask(reply("```\n" + answer() + "\n```"))["suggested_by"] == "llm"


def test_unknown_target_and_unknown_header_dropped():
    m = dict(TARGETS) | {"Fund": "fund_label"}
    s = ask(reply(answer(m | {"Not a column": "nav"})))
    assert s["mapping"]["Fund"] is None and "Not a column" not in s["mapping"]
    m2 = dict(TARGETS) | {"Investor": "fund_name"}  # target used twice: the first one keeps it
    assert ask(reply(answer(m2)))["mapping"]["Investor"] is None


def test_bad_output_returns_none():
    for content in ("sure! here is the mapping", "[]", answer(decimal=";"), answer(date_format="yyyy-mm-dd"),
                    json.dumps({"mapping": "x", "date_format": "%Y-%m-%d", "decimal": "."}),
                    answer(date_format="%d/%m/%Y")):  # format does not parse the sample dates
        assert ask(reply(content)) is None, content


def llm_app(app, transport):
    app.state.llm = functools.partial(ingest.llm_suggest, "k", "https://llm.test/v1", "m", transport=transport)
    return app


def test_upload_uses_llm_suggestion(app, login):
    llm_app(app, reply(answer()))
    j = upload(login(), csv_bytes(GOOD)).json()
    assert j["suggestion"]["suggested_by"] == "llm" and j["suggestion"]["mapping"]["Paid In"] == "contributions"


def test_timeout_falls_back_to_heuristic(app, login):
    def slow(request):
        raise httpx.ReadTimeout("model too slow", request=request)
    llm_app(app, httpx.MockTransport(slow))
    r = upload(login(), csv_bytes(GOOD))
    assert r.status_code == 201 and r.json()["suggestion"]["suggested_by"] == "heuristic"


def test_http_error_and_garbage_fall_back(app, login):
    llm_app(app, httpx.MockTransport(lambda r: httpx.Response(500, text="oops")))
    c = login()
    assert upload(c, csv_bytes(GOOD)).json()["suggestion"]["suggested_by"] == "heuristic"
    llm_app(app, reply("no json here"))
    other = GOOD[:1] + ["LP Two"] + GOOD[2:]
    assert upload(c, csv_bytes(other)).json()["suggestion"]["suggested_by"] == "heuristic"


def test_llm_on_only_with_key(tmp_path, monkeypatch):
    from hub.main import create_app
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert create_app(str(tmp_path / "a.db"), dev_login=True).state.llm is None
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_MODEL", "some-model")
    f = create_app(str(tmp_path / "b.db"), dev_login=True).state.llm
    assert f.args == ("k", "https://api.openai.com/v1", "some-model")

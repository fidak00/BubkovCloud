import io

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.ai import _parse_json, _validate
from app.main import app

SAMPLE = (
    "Fotosyntéza je proces, pri ktorom rastliny premieňajú svetelnú energiu na chemickú. "
    "Prebieha v chloroplastoch, ktoré obsahujú zelené farbivo chlorofyl. "
    "Výsledkom fotosyntézy je glukóza a kyslík, ktorý sa uvoľňuje do ovzdušia. "
    "Svetelná fáza prebieha na tylakoidných membránach a vzniká v nej ATP. "
    "Temnostná fáza, nazývaná aj Calvinov cyklus, prebieha v stróme chloroplastu."
)


@pytest.fixture
def client(monkeypatch, tmp_path):
    import app.config as cfg
    import app.ollama as oll

    for env in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(env, raising=False)  # žiadne kľúče → demo režim
    monkeypatch.setattr(cfg, "CONFIG_DIR", tmp_path)        # nepíš do skutočného ~
    monkeypatch.setattr(cfg, "CONFIG_FILE", tmp_path / "config.json")
    # Ollama „nebeží“ (aj keby u vývojára náhodou bežala)
    monkeypatch.setattr(oll, "OLLAMA_URL", "http://127.0.0.1:9")
    oll.invalidate_cache()
    return TestClient(app)


def test_health(client):
    assert client.get("/api/health").json() == {
        "ok": True, "version": "1.0.0", "demo_mode": True, "provider": "demo", "model": None}


def test_index(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "študijný parťák" in r.text


@pytest.mark.parametrize("mode,key", [("summary", "sections"), ("flashcards", "cards"), ("quiz", "questions")])
def test_generate_demo(client, mode, key):
    r = client.post("/api/generate", json={"text": SAMPLE, "mode": mode, "count": 3})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["demo"] is True
    assert len(data[key]) > 0


def test_quiz_answers_are_valid(client):
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz", "count": 5}).json()
    for q in data["questions"]:
        assert len(q["options"]) == 4
        assert 0 <= q["answer"] < 4
        assert "_____" in q["question"]


def test_generate_rejects_short_text(client):
    r = client.post("/api/generate", json={"text": "krátke", "mode": "quiz"})
    assert r.status_code == 422


def test_generate_rejects_bad_mode(client):
    r = client.post("/api/generate", json={"text": SAMPLE, "mode": "hack"})
    assert r.status_code == 422


def test_extract_txt(client):
    r = client.post("/api/extract", files={"file": ("poznamky.txt", SAMPLE.encode(), "text/plain")})
    assert r.status_code == 200
    assert r.json()["chars"] == len(SAMPLE)


def test_extract_rejects_unknown_type(client):
    r = client.post("/api/extract", files={"file": ("x.exe", b"abc", "application/octet-stream")})
    assert r.status_code == 400


def test_extract_empty_pdf(client):
    buf = io.BytesIO()
    w = PdfWriter()
    w.add_blank_page(200, 200)
    w.write(buf)
    r = client.post("/api/extract", files={"file": ("sken.pdf", buf.getvalue(), "application/pdf")})
    assert r.status_code == 400
    assert "OCR" in r.json()["detail"]


def test_parse_json_strips_markdown():
    assert _parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert _parse_json('Tu je výsledok: {"a": 2} hotovo') == {"a": 2}


def test_validate_drops_broken_questions():
    data = {"questions": [
        {"question": "ok", "options": ["a", "b"], "answer": 1},
        {"question": "zlý index", "options": ["a", "b"], "answer": 5},
        {"question": "bez možností", "answer": 0},
    ]}
    assert len(_validate("quiz", data)["questions"]) == 1


def test_settings_save_and_remove(client, tmp_path):
    s = client.get("/api/settings").json()
    assert s["keys"]["claude"]["set"] is False
    assert client.post("/api/settings", json={"keys": {"claude": "zlykluc"}}).status_code == 400
    assert client.post("/api/settings", json={"keys": {"groq": "zly"}}).status_code == 400
    assert client.post("/api/settings", json={"keys": {"gemini": "AIza s medzerou"}}).status_code == 400

    r = client.post("/api/settings", json={"keys": {"claude": "sk-ant-test-1234567890"}})
    assert r.json()["keys"]["claude"] == {"set": True, "masked": "sk-ant…7890"}
    assert "sk-ant-test-1234567890" in (tmp_path / "config.json").read_text()
    assert r.json()["active_provider"] == "claude"

    r = client.post("/api/settings", json={"keys": {"claude": ""}})
    assert r.json()["keys"]["claude"]["set"] is False
    assert "sk-ant" not in (tmp_path / "config.json").read_text()


def test_old_api_key_field_still_works(client):
    r = client.post("/api/settings", json={"api_key": "sk-ant-test-1234567890"})
    assert r.json()["keys"]["claude"]["set"] is True


def test_old_config_format_is_read(client, tmp_path):
    (tmp_path / "config.json").write_text('{"anthropic_api_key": "sk-ant-stary-123456"}')
    assert client.get("/api/settings").json()["keys"]["claude"]["set"] is True


def test_claude_model_choice(client):
    assert client.get("/api/settings").json()["claude_model"] == "claude-haiku-5-5"
    r = client.post("/api/settings", json={"claude_model": "claude-sonnet-5-5"})
    assert r.json()["claude_model"] == "claude-sonnet-5-5"
    assert client.post("/api/settings", json={"claude_model": "gpt-5"}).status_code == 400


# ------------------------------------------------------------ lokálna AI (Ollama)
import json

import httpx


@pytest.fixture
def fake_ollama(monkeypatch):
    """Falošná Ollama – zaznamená požiadavky a vráti pripravené odpovede."""
    import app.ollama as oll

    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.url.path, body))
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3.5:4b", "size": 3_400_000_000}]})
        if request.url.path == "/api/chat":
            if body["model"] != "qwen3.5:4b":
                return httpx.Response(404, json={"error": "model not found"})
            content = json.dumps({"questions": [{
                "question": "Kde prebieha fotosyntéza?",
                "options": ["V chloroplastoch", "V jadre", "V mitochondriách", "V ribozómoch"],
                "answer": 0, "explanation": "Text to uvádza priamo."}]})
            return httpx.Response(200, json={"message": {"role": "assistant", "content": content}})
        if request.url.path == "/api/pull":
            lines = [{"status": "pulling manifest"},
                     {"status": "downloading", "total": 100, "completed": 50},
                     {"status": "success"}]
            return httpx.Response(200, text="\n".join(json.dumps(l) for l in lines))
        return httpx.Response(404)

    def fake_client(timeout=5.0):
        return httpx.Client(base_url="http://ollama.test", transport=httpx.MockTransport(handler))

    monkeypatch.setattr(oll, "_client", fake_client)
    oll.invalidate_cache()
    return calls


def test_auto_uses_local_ai_when_no_keys(client, fake_ollama):
    h = client.get("/api/health").json()
    assert (h["provider"], h["model"]) == ("ollama", "qwen3.5:4b")


def test_generate_with_local_ai(client, fake_ollama):
    r = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz", "count": 3})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["provider"] == "ollama" and data["demo"] is False
    assert data["questions"][0]["options"][0] == "V chloroplastoch"
    path, body = fake_ollama[-1]
    assert path == "/api/chat"
    assert body["format"]["required"] == ["questions"]  # vynútená JSON schéma
    assert "fotosyntéza" in body["messages"][1]["content"].lower()


def test_missing_local_model_gives_clear_error(client, fake_ollama):
    client.post("/api/settings", json={"provider": "ollama", "ollama_model": "gemma4:12b"})
    r = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"})
    assert r.status_code == 502
    assert "nie je stiahnutý" in r.json()["detail"]


def test_settings_lists_ollama_models(client, fake_ollama):
    s = client.get("/api/settings").json()
    assert s["ollama"]["running"] is True
    assert s["ollama"]["models"][0]["name"] == "qwen3.5:4b"
    assert any(m["name"] == "qwen3.5:4b" for m in s["ollama"]["recommended"])


def test_pull_streams_progress(client, fake_ollama):
    r = client.post("/api/ollama/pull", json={"model": "qwen3.5:4b"})
    lines = [json.loads(l) for l in r.text.splitlines() if l]
    assert lines[-1]["status"] == "success"


def test_pull_rejects_bad_name(client, fake_ollama):
    r = client.post("/api/ollama/pull", json={"model": "../../etc; rm -rf"})
    assert "error" in r.text


def test_demo_provider_forced(client, fake_ollama):
    client.post("/api/settings", json={"provider": "demo"})
    assert client.get("/api/health").json()["provider"] == "demo"


def test_ollama_status_is_cached(client, fake_ollama):
    for _ in range(5):
        client.get("/api/health")
    assert sum(1 for path, _ in fake_ollama if path == "/api/tags") == 1
    client.get("/api/settings?fresh=1")  # „Skontrolovať znova“ obíde cache
    assert sum(1 for path, _ in fake_ollama if path == "/api/tags") == 2


def test_ping_is_cheap(client, fake_ollama):
    assert client.get("/api/ping").json() == {"ok": True}
    assert fake_ollama == []



# ------------------------------------------------------------ cloud: Gemini / Groq
QUIZ_JSON = json.dumps({"questions": [{
    "question": "Kde prebieha fotosyntéza?",
    "options": ["V chloroplastoch", "V jadre", "V mitochondriách", "V ribozómoch"],
    "answer": 0, "explanation": "Uvádza to text."}]})


@pytest.fixture
def fake_cloud(monkeypatch):
    """Falošné Gemini a Groq API. Správanie sa nastaví cez slovník `mode`."""
    import app.cloud as cl

    state = {"gemini": "ok", "gemini_flash": "ok", "groq": "ok", "calls": []}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        host = request.url.host
        state["calls"].append((host, request.url.path, body, dict(request.headers)))
        if host == "generativelanguage.googleapis.com":
            if "gemini-3.8-flash:" in request.url.path and state["gemini_flash"] == "limit":
                return httpx.Response(429, json={"error": {"message": "quota"}})
            if state["gemini"] == "limit":
                return httpx.Response(429, json={"error": {"message": "quota"}})
            if state["gemini"] == "badkey":
                return httpx.Response(403, json={"error": {"message": "API key not valid"}})
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [
                {"text": "premýšľam…", "thought": True}, {"text": QUIZ_JSON}]}}]})
        if host == "api.groq.com":
            if state["groq"] == "limit":
                return httpx.Response(429, json={"error": {"message": "rate limit"}})
            return httpx.Response(200, json={"choices": [{"message": {"content": QUIZ_JSON}}]})
        return httpx.Response(404)

    monkeypatch.setattr(cl, "_client", lambda timeout=120.0: httpx.Client(transport=httpx.MockTransport(handler)))
    return state


def test_gemini_is_first_in_auto(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert client.get("/api/settings").json()["chain"] == ["gemini", "groq", "claude"]
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"}).json()
    assert (data["provider"], data["model"]) == ("gemini", "gemini-3.8-flash")
    assert data["fallback_errors"] == []
    host, path, body, headers = fake_cloud["calls"][0]
    assert headers["x-goog-api-key"] == "AIza-test"
    assert body["generationConfig"]["responseMimeType"] == "application/json"


def test_gemini_falls_back_to_flash_lite(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    fake_cloud["gemini_flash"] = "limit"
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"}).json()
    assert (data["provider"], data["model"]) == ("gemini", "gemini-3.5-flash-lite")


def test_falls_back_to_groq_when_gemini_limit(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake_cloud["gemini"] = "limit"
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"}).json()
    assert data["provider"] == "groq"
    assert "Gemini" in data["fallback_errors"][0]
    groq_call = [c for c in fake_cloud["calls"] if c[0] == "api.groq.com"][0]
    assert groq_call[2]["response_format"] == {"type": "json_object"}
    assert groq_call[3]["authorization"] == "Bearer gsk_test"


def test_falls_back_to_local_ai(client, fake_cloud, fake_ollama, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake_cloud["gemini"] = fake_cloud["groq"] = "limit"
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"}).json()
    assert data["provider"] == "ollama"
    assert len(data["fallback_errors"]) == 2


def test_all_providers_fail_gives_readable_error(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-zly")
    fake_cloud["gemini"] = "badkey"
    r = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"})
    assert r.status_code == 502
    assert "neplatný" in r.json()["detail"]


def test_groq_gets_shorter_text(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    long_text = SAMPLE * 200  # ~80 000 znakov
    data = client.post("/api/generate", json={"text": long_text, "mode": "quiz"}).json()
    assert data["truncated"] is True
    sent = fake_cloud["calls"][0][2]["messages"][1]["content"]
    assert len(sent) < 16_000


def test_explicit_provider_without_key_is_demo(client, fake_cloud):
    client.post("/api/settings", json={"provider": "gemini"})
    assert client.get("/api/health").json()["provider"] == "demo"


def test_claude_uses_selected_model(client, monkeypatch):
    import app.cloud as cl

    seen = {}

    def fake_claude(key, model, system, user):
        seen.update(key=key, model=model)
        return QUIZ_JSON, model

    monkeypatch.setattr(cl, "claude", fake_claude)
    client.post("/api/settings", json={"keys": {"claude": "sk-ant-test-123456"}})
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"}).json()
    assert data["provider"] == "claude"
    assert seen == {"key": "sk-ant-test-123456", "model": "claude-haiku-5-5"}

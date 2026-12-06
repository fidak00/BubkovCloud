import io

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from app.prompts import parse_json as _parse_json, validate as _validate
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
    import app.ai as ai_mod
    ai_mod._down.clear()  # circuit breaker je stav modulu
    return TestClient(app)


def test_health(client):
    assert client.get("/api/health").json() == {
        "ok": True, "version": "1.1.0", "demo_mode": True, "provider": "demo", "model": None}


def test_index(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Študijný parťák" in r.text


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
        assert len(q["correct"]) == 1 and 0 <= q["correct"][0] < 4
        assert "___" in q["question"]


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

    state = {"gemini": "ok", "gemini_flash": "ok", "groq": "ok", "calls": [],
             "groq_reply": None, "gemini_reply": None}
    cl._gemini_cache.clear()

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        host = request.url.host
        state["calls"].append((host, request.url.path, body, dict(request.headers)))
        if host == "generativelanguage.googleapis.com" and request.method == "GET":
            if state["gemini"] == "badkey":
                return httpx.Response(400, json={"error": {"code": 400, "status": "INVALID_ARGUMENT",
                                                           "message": "API key not valid. Please pass a valid API key."}})
            if state["gemini"] == "location":
                return httpx.Response(400, json={"error": {"status": "FAILED_PRECONDITION",
                                                           "message": "User location is not supported for the API use."}})
            names = ["gemini-3.1-pro-preview", "gemini-3.6-flash", "gemini-3.8-flash",
                     "gemini-3.8-flash-image", "gemini-3.5-flash-lite", "gemini-embedding-001"]
            return httpx.Response(200, json={"models": [
                {"name": f"models/{n}", "supportedGenerationMethods":
                 ["embedContent"] if "embedding" in n else ["generateContent"]} for n in names]})
        if host == "generativelanguage.googleapis.com":
            if state["gemini_reply"] is not None:
                return httpx.Response(200, json={"candidates": [{"content": {"parts": [
                    {"text": state["gemini_reply"]}]}}]})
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
            if state["groq"] == "failed_generation":
                return httpx.Response(400, json={"error": {
                    "message": "Failed to validate JSON", "code": "json_validate_failed",
                    "failed_generation": state["groq_reply"]}})
            if state["groq_reply"] is not None:
                return httpx.Response(200, json={"choices": [{"message": {"content": state["groq_reply"]}}]})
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
    assert fake_cloud["calls"][0][1] == "/v1beta/models"  # najprv zistí dostupné modely
    host, path, body, headers = fake_cloud["calls"][1]
    assert path == "/v1beta/models/gemini-3.8-flash:generateContent"
    assert headers["x-goog-api-key"] == "AIza-test"
    assert body["generationConfig"]["responseMimeType"] == "application/json"


def test_gemini_falls_back_to_next_model_on_limit(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    fake_cloud["gemini_flash"] = "limit"  # gemini-3.8-flash minul denný limit
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"}).json()
    assert (data["provider"], data["model"]) == ("gemini", "gemini-3.6-flash")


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



# ------------------------------------------------------------ Gemini: modely a chyby
def test_gemini_discovers_best_models(client, fake_cloud, monkeypatch):
    import app.cloud as cl

    models = cl.gemini_models("AIza-test")
    assert models == ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite"]


def test_gemini_location_error_is_explained(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake_cloud["gemini"] = "location"
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"}).json()
    assert data["provider"] == "groq"
    assert "krajine" in data["fallback_errors"][0]


def test_key_test_endpoint(client, fake_cloud, monkeypatch):
    assert client.post("/api/settings/test", json={"provider": "gemini"}).json()["ok"] is False
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    fake_cloud["gemini_reply"] = '{"ok": true}'
    r = client.post("/api/settings/test", json={"provider": "gemini"}).json()
    assert r["ok"] is True and r["model"] == "gemini-3.8-flash"
    assert r["models"][0] == "gemini-3.8-flash"
    fake_cloud["gemini"] = "badkey"
    r = client.post("/api/settings/test", json={"provider": "gemini"}).json()
    assert r["ok"] is False and "neplatný" in r["error"]


# ------------------------------------------------------------ LaTeX / vzorce
def test_latex_with_single_backslashes_is_repaired():
    from app.prompts import parse_json

    # model NEzdvojil spätné lomky: "\f" by bol form-feed, "\t" tabulátor, "\n" nový riadok…
    raw = r'{"q": "Kinetická energia $E_k = \frac{1}{2} m v^2$, uhol $\theta$, $\nu$, $\sqrt{2}$, 10\,\%", "n": "a\nb"}'
    data = parse_json(raw)
    assert r"\frac{1}{2}" in data["q"] and r"\theta" in data["q"] and r"\nu" in data["q"]
    assert r"\sqrt{2}" in data["q"] and r"\," in data["q"]
    assert data["n"] == "a\nb"  # skutočný nový riadok ostal


def test_correct_latex_is_untouched():
    from app.prompts import parse_json

    good = json.dumps({"q": r"$\frac{a}{b}$ a \theta", "n": "riadok1\nriadok2"})
    assert parse_json(good) == json.loads(good)


def test_groq_failed_generation_is_recovered(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake_cloud["groq"] = "failed_generation"
    fake_cloud["groq_reply"] = (
        r'{"questions": [{"type": "numeric", "question": "Teleso $m = 2\,kg$ zrýchľuje '
        r'$a = 3\,\mathrm{m/s^2}$. Aká je sila?", "answer_value": 6, "unit": "N", '
        r'"explanation": "$F = m \cdot a$"}]}')
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz",
                                               "options": {"types": ["numeric"]}}).json()
    q = data["questions"][0]
    assert q["type"] == "numeric" and q["answer_value"] == 6.0 and q["unit"] == "N"
    assert r"\cdot" in q["explanation"]


# ------------------------------------------------------------ typy otázok a nastavenia
def test_all_question_types_are_normalized():
    from app.prompts import validate

    data = validate("quiz", {"questions": [
        {"type": "single", "question": "A?", "options": ["a", "b", "c"], "correct": [1], "explanation": "x"},
        {"type": "single", "question": "Viac?", "options": ["a", "b", "c"], "correct": [0, 2]},
        {"type": "multi", "question": "M?", "options": ["a", "b", "c", "d"], "correct": [3, 0, 0]},
        {"type": "truefalse", "question": "Zem je guľatá.", "correct": True},
        {"type": "truefalse", "question": "T?", "correct": "nepravda"},
        {"type": "fill", "question": "Sila sa meria v ___.", "accepted": "newtonoch"},
        {"type": "numeric", "question": "Koľko?", "answer_value": "9,81 m/s²", "unit": "m/s^2"},
        {"type": "open", "question": "Vysvetli.", "model_answer": "Preto."},
        {"type": "single", "question": "Zlý index", "options": ["a", "b"], "correct": [7]},
        {"type": "numeric", "question": "Bez čísla", "answer_value": "neviem"},
        {"question": "", "options": ["a", "b"], "correct": [0]},
        {"question": "Starý formát", "options": ["a", "b"], "answer": 1},
    ]})
    qs = data["questions"]
    assert [q["type"] for q in qs] == ["single", "multi", "multi", "truefalse", "truefalse",
                                       "fill", "numeric", "open", "single"]
    assert qs[2]["correct"] == [0, 3]
    assert qs[3]["correct"] == [0] and qs[4]["correct"] == [1]
    assert qs[5]["accepted"] == ["newtonoch"]
    assert qs[6]["answer_value"] == 9.81 and qs[6]["tolerance"] == 0.02
    assert qs[8]["correct"] == [1]


def test_options_are_clamped_and_reach_the_prompt(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz", "options": {
        "types": ["numeric", "truefalse", "hack"], "count": 999, "difficulty": "hard",
        "choices": 5, "focus": "Calvinov cyklus"}}).json()
    assert data["options"] == {"types": ["numeric", "truefalse"], "count": 40, "difficulty": "hard",
                               "choices": 5, "focus": "Calvinov cyklus"}
    prompt = fake_cloud["calls"][0][2]["messages"][1]["content"]
    assert "presne 40 otázkami" in prompt and "Calvinov cyklus" in prompt
    assert "numeric" in prompt and "truefalse" in prompt and "ťažká" in prompt


def test_summary_and_card_options(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake_cloud["groq_reply"] = json.dumps({"title": "T", "sections": [{"heading": "H", "points": ["p"]}],
                                           "key_terms": [], "formulas": [{"name": "Sila", "formula": "$F = ma$", "meaning": "m"}]})
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "summary",
                                               "options": {"length": "cheatsheet"}}).json()
    assert data["formulas"][0]["formula"] == "F = ma"
    assert "ťahák" in fake_cloud["calls"][-1][2]["messages"][1]["content"]
    fake_cloud["groq_reply"] = json.dumps({"cards": [{"front": "F?", "back": "$F=ma$"}]})
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "flashcards",
                                               "options": {"kind": "formulas", "count": 2}}).json()
    assert data["options"]["count"] == 5  # minimum
    assert "vzorce" in fake_cloud["calls"][-1][2]["messages"][1]["content"]


# ------------------------------------------------------------ knižnica
def test_library_saves_lists_and_records_attempts(client):
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz",
                                               "source_name": "Fyzika - kapitola 2.pdf"}).json()
    item_id = data["id"]
    items = client.get("/api/library").json()
    assert items[0]["id"] == item_id and items[0]["title"] == "Fyzika - kapitola 2"
    assert items[0]["mode"] == "quiz" and items[0]["attempts"] == 0

    full = client.get(f"/api/library/{item_id}").json()
    assert full["text"] == SAMPLE and full["result"]["questions"]

    s = client.post(f"/api/library/{item_id}/attempt", json={"score": 3, "total": 4, "seconds": 90}).json()
    assert s["best_percent"] == 75 and s["attempts"] == 1
    client.post(f"/api/library/{item_id}/attempt", json={"score": 1, "total": 4})
    s = client.get("/api/library").json()[0]
    assert s["best_percent"] == 75 and s["last_percent"] == 25

    assert client.patch(f"/api/library/{item_id}", json={"title": "Fyzika – Newton"}).json()["title"] == "Fyzika – Newton"
    assert client.delete(f"/api/library/{item_id}").json() == {"ok": True}
    assert client.get("/api/library").json() == []


def test_library_rejects_bad_ids(client):
    assert client.get("/api/library/../../etc/passwd").status_code == 404
    assert client.get("/api/library/abc").status_code == 404
    assert client.delete("/api/library/" + "0" * 32).status_code == 404


def test_generate_without_saving(client):
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz", "save": False}).json()
    assert "id" not in data
    assert client.get("/api/library").json() == []



# ------------------------------------------------------------ circuit breaker a názvy
def test_failing_provider_is_skipped_next_time(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake_cloud["gemini"] = "location"
    first = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"}).json()
    assert first["provider"] == "groq"
    s = client.get("/api/settings").json()
    assert s["chain"] == ["groq", "gemini"] and s["active_provider"] == "groq"
    assert "krajine" in s["down"]["gemini"]
    calls_before = len(fake_cloud["calls"])
    second = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"}).json()
    assert second["provider"] == "groq" and second["fallback_errors"] == []
    assert all(c[0] == "api.groq.com" for c in fake_cloud["calls"][calls_before:])


def test_successful_key_test_restores_provider(client, fake_cloud, monkeypatch):
    import app.ai as ai_mod

    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    ai_mod.mark_down("gemini", ValueError("výpadok"))
    assert client.get("/api/settings").json()["down"] == {"gemini": "výpadok"}
    fake_cloud["gemini_reply"] = '{"ok": true}'
    assert client.post("/api/settings/test", json={"provider": "gemini"}).json()["ok"] is True
    assert client.get("/api/settings").json()["down"] == {}


def test_ai_title_is_used_in_library(client, fake_cloud, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    fake_cloud["groq_reply"] = json.dumps({"title": "Newtonove zákony", "questions": json.loads(QUIZ_JSON)["questions"]})
    data = client.post("/api/generate", json={"text": SAMPLE, "mode": "quiz"}).json()
    assert data["library_title"] == "Newtonove zákony"
    assert client.get("/api/library").json()[0]["title"] == "Newtonove zákony"

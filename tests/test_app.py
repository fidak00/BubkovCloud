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

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)  # demo režim
    monkeypatch.setattr(cfg, "CONFIG_DIR", tmp_path)        # nepíš do skutočného ~
    monkeypatch.setattr(cfg, "CONFIG_FILE", tmp_path / "config.json")
    # Ollama „nebeží“ (aj keby u vývojára náhodou bežala)
    monkeypatch.setattr(oll, "OLLAMA_URL", "http://127.0.0.1:9")
    oll.invalidate_cache()
    return TestClient(app)


def test_health(client):
    assert client.get("/api/health").json() == {
        "ok": True, "demo_mode": True, "provider": "demo", "model": None}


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
    assert client.get("/api/settings").json()["has_key"] is False
    assert client.post("/api/settings", json={"api_key": "zlykluc"}).status_code == 400

    r = client.post("/api/settings", json={"api_key": "sk-ant-test-1234567890"})
    assert r.json()["has_key"] is True
    assert r.json()["key"] == "sk-ant-…7890"
    assert r.json()["active_provider"] == "claude"  # auto: Ollama nebeží → Claude
    assert "sk-ant-test-1234567890" in (tmp_path / "config.json").read_text()
    assert client.get("/api/health").json()["demo_mode"] is False

    r = client.post("/api/settings", json={"api_key": ""})
    assert r.json()["has_key"] is False
    assert "anthropic_api_key" not in (tmp_path / "config.json").read_text()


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


def test_auto_prefers_local_ai(client, fake_ollama, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-nieco")  # aj s kľúčom vyhrá lokálna AI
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

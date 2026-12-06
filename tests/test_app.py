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
def client(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)  # demo režim
    return TestClient(app)


def test_health(client):
    assert client.get("/api/health").json() == {"ok": True, "demo_mode": True}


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


def test_settings_save_and_remove(client, tmp_path, monkeypatch):
    import app.config as cfg

    monkeypatch.setattr(cfg, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(cfg, "CONFIG_FILE", tmp_path / "config.json")

    assert client.get("/api/settings").json()["has_key"] is False
    assert client.post("/api/settings", json={"api_key": "zlykluc"}).status_code == 400

    r = client.post("/api/settings", json={"api_key": "sk-ant-test-1234567890"})
    assert r.json() == {"has_key": True, "key": "sk-ant-…7890"}
    assert "sk-ant-test-1234567890" in (tmp_path / "config.json").read_text()
    assert client.get("/api/health").json()["demo_mode"] is False

    r = client.post("/api/settings", json={"api_key": ""})
    assert r.json()["has_key"] is False
    assert "anthropic_api_key" not in (tmp_path / "config.json").read_text()

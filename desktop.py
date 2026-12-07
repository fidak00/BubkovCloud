"""Desktopová verzia AI študijného parťáka.

Spustí FastAPI server na pozadí (iba na 127.0.0.1) a otvorí ho
v natívnom okne cez pywebview – bez prehliadača a bez terminálu.

    python desktop.py             # spustí appku
    python desktop.py --selftest  # overí, že server naštartuje (pre CI)
"""

from __future__ import annotations

import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

if "--selftest" in sys.argv:
    # selftest beží v izolovanom priečinku a bez AI (žiadne skutočné kľúče ani Ollama)
    os.environ["STUDIJNY_PARTAK_HOME"] = tempfile.mkdtemp(prefix="partak-selftest-")
    os.environ["OLLAMA_HOST"] = "127.0.0.1:9"
    for _key in ("GEMINI_API_KEY", "GROQ_API_KEY", "ANTHROPIC_API_KEY"):
        os.environ.pop(_key, None)

import uvicorn  # noqa: E402

from app.config import CONFIG_DIR  # noqa: E402
from app.main import app  # noqa: E402

APP_NAME = "AI študijný parťák"
PREFERRED_PORT = 47821  # pevný port → localStorage (nastavenia okna) prežije reštart


def _free_port() -> int:
    for port in (PREFERRED_PORT, 0):
        with socket.socket() as s:
            if sys.platform != "win32":  # port v TIME_WAIT po minulom spustení je OK
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("Nenašiel sa voľný port")


def start_server() -> tuple[uvicorn.Server, str]:
    port = _free_port()
    # log_config=None: v okennom režime (bez konzoly) nie je stdout/stderr
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None, access_log=False)
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()

    url = f"http://127.0.0.1:{port}"
    for _ in range(100):  # max ~10 s
        try:
            urllib.request.urlopen(url + "/api/ping", timeout=1)
            return server, url
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Server sa nepodarilo spustiť")


def selftest() -> int:
    # v okennom režime by neodchytená výnimka otvorila chybové okno a CI by čakalo
    try:
        return _selftest()
    except Exception as exc:  # noqa: BLE001
        print("SELFTEST FAIL", repr(exc))
        return 1


def _selftest() -> int:
    server, url = start_server()
    body = urllib.request.urlopen(url + "/").read().decode("utf-8")
    js = urllib.request.urlopen(url + "/static/js/quiz.js").read().decode("utf-8")
    katex = urllib.request.urlopen(url + "/static/vendor/katex/katex.min.js").read()
    req = urllib.request.Request(
        url + "/api/generate",
        data=json.dumps({"text": "Toto je testovacia veta o fotosyntéze v listoch. " * 3,
                         "mode": "quiz", "count": 3, "save": False}).encode(),
        headers={"Content-Type": "application/json"},
    )
    quiz = json.loads(urllib.request.urlopen(req, timeout=60).read())

    # PDF: uloženie + vykreslenie strany (overí, že je pribalené pdfium a Pillow)
    import io

    from pypdf import PdfWriter

    from app import materials

    buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(300, 400)
    writer.write(buf)
    material = materials.save_pdf(buf.getvalue(), "selftest.pdf")
    png = urllib.request.urlopen(f"{url}/api/materials/{material['id']}/pages/1.png?w=200").read()

    ok = ("Študijný parťák" in body and "const Quiz" in js and len(katex) > 100_000
          and len(quiz["questions"]) > 0 and png[:4] == b"\x89PNG")
    server.should_exit = True
    print("SELFTEST", "OK" if ok else "FAIL", url)
    return 0 if ok else 1


def main() -> None:
    if "--selftest" in sys.argv:
        sys.exit(selftest())

    import webview  # pywebview

    server, url = start_server()
    webview.create_window(
        APP_NAME, url, width=1000, height=820, min_size=(420, 600), text_select=True
    )
    storage = Path(CONFIG_DIR) / "webview"
    storage.mkdir(parents=True, exist_ok=True)
    webview.start(private_mode=False, storage_path=str(storage))
    server.should_exit = True


if __name__ == "__main__":
    main()

"""Úložisko nahratých PDF: analýza strán, obrázkov a skenov, náhľady strán.

PDF sa uloží raz (podľa SHA-256 obsahu) do ~/.studijny-partak/materials/,
aby ho Gemini mohol „vidieť“ celé – aj s obrázkami – a aby sa dal z rovnakého
materiálu neskôr vytvoriť nový test. Náhľady strán sa vykresľujú cez pdfium.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path

from pypdf import PdfReader

from app import config

ID_RE = re.compile(r"^[a-f0-9]{32}$")
MAX_PDF_BYTES = 50 * 1024 * 1024
MIN_PAGE_CHARS = 40  # strana s menej znakmi a s obrázkom = naskenovaná


def _dir() -> Path:
    d = Path(config.CONFIG_DIR) / "materials"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _path(material_id: str, suffix: str) -> Path:
    if not ID_RE.match(material_id or ""):
        raise KeyError(material_id)
    return _dir() / f"{material_id}{suffix}"


def _count_images(page) -> int:
    """Počet obrázkov na strane (bez dekódovania – len zo zdrojov strany)."""
    def walk(resources, depth=0) -> int:
        if resources is None or depth > 2:
            return 0
        try:
            xobjects = resources.get("/XObject")
            if xobjects is None:
                return 0
            xobjects = xobjects.get_object()
            total = 0
            for ref in xobjects.values():
                obj = ref.get_object()
                subtype = obj.get("/Subtype")
                if subtype == "/Image":
                    w, h = obj.get("/Width", 0), obj.get("/Height", 0)
                    if int(w) * int(h) >= 64 * 64:  # ignoruj drobné ikonky a linky
                        total += 1
                elif subtype == "/Form":
                    total += walk(obj.get("/Resources"), depth + 1)
            return total
        except Exception:  # noqa: BLE001 – poškodené PDF nesmie zhodiť nahratie
            return 0

    try:
        return walk(page.get("/Resources"))
    except Exception:  # noqa: BLE001
        return 0


def analyze(data: bytes) -> dict:
    reader = PdfReader(io.BytesIO(data))
    page_texts, image_pages, scanned_pages, images = [], [], [], 0
    for n, page in enumerate(reader.pages, start=1):
        try:
            text = (page.extract_text() or "").strip()
        except Exception:  # noqa: BLE001
            text = ""
        count = _count_images(page)
        images += count
        if count:
            image_pages.append(n)
        if count and len(text) < MIN_PAGE_CHARS:
            scanned_pages.append(n)
        page_texts.append(text)
    pages = len(page_texts)
    # text so značkami strán → aj AI bez PDF vie uviesť, z ktorej strany otázka je
    text = "\n\n".join(f"[strana {i}]\n{t}" for i, t in enumerate(page_texts, start=1) if t)
    return {
        "pages": pages,
        "images": images,
        "image_pages": image_pages,
        "scanned_pages": len(scanned_pages),
        "scanned": pages > 0 and len(scanned_pages) >= max(1, pages // 2),
        "chars": sum(len(t) for t in page_texts),
        "text": text,
    }


def save_pdf(data: bytes, filename: str) -> dict:
    """Uloží PDF a vráti jeho popis (bez textu)."""
    if len(data) > MAX_PDF_BYTES:
        raise ValueError("PDF je väčšie ako 50 MB.")
    material_id = hashlib.sha256(data).hexdigest()[:32]
    meta_path = _path(material_id, ".json")
    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        text = _path(material_id, ".txt").read_text(encoding="utf-8")
    else:
        info = analyze(data)
        text = info.pop("text")
        meta = {"id": material_id, "filename": filename, "size": len(data), **info}
        _path(material_id, ".pdf").write_bytes(data)
        _path(material_id, ".txt").write_text(text, encoding="utf-8")
        meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    meta = {**meta, "filename": filename}
    return {**meta, "text": text}


def get_meta(material_id: str) -> dict:
    try:
        return json.loads(_path(material_id, ".json").read_text(encoding="utf-8"))
    except OSError as exc:
        raise KeyError(material_id) from exc


def get_pdf(material_id: str) -> bytes:
    try:
        return _path(material_id, ".pdf").read_bytes()
    except OSError as exc:
        raise KeyError(material_id) from exc


def _figure_box(page) -> tuple[float, float, float, float] | None:
    """Spoločný obdĺžnik obrázkov na strane (v bodoch PDF), alebo None."""
    import pypdfium2.raw as pdfium_c

    boxes = []
    try:
        for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE], max_depth=3):
            left, bottom, right, top = obj.get_bounds()
            if (right - left) * (top - bottom) >= 48 * 48:  # ignoruj ikonky a linky
                boxes.append((left, bottom, right, top))
    except Exception:  # noqa: BLE001
        return None
    if not boxes:
        return None
    pad = 12
    w, h = page.get_width(), page.get_height()
    return (max(0, min(b[0] for b in boxes) - pad), max(0, min(b[1] for b in boxes) - pad),
            min(w, max(b[2] for b in boxes) + pad), min(h, max(b[3] for b in boxes) + pad))


def render_page(material_id: str, page: int, width: int = 900, crop: bool = False) -> bytes:
    """PNG náhľad strany; crop=True vystrihne len obrázky/grafy (cache na disku)."""
    width = max(200, min(1600, int(width)))
    meta = get_meta(material_id)
    if not 1 <= page <= meta["pages"]:
        raise KeyError(page)
    cache = _path(material_id, f"_p{page}_w{width}{'_crop' if crop else ''}.png")
    if cache.exists():
        return cache.read_bytes()
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(str(_path(material_id, ".pdf")))
    try:
        p = pdf[page - 1]
        box = _figure_box(p) if crop and p.get_rotation() == 0 else None
        page_h = p.get_height()
        if box:
            scale = min(4.0, width / max(1.0, box[2] - box[0]))
        else:
            scale = width / p.get_width()
        image = p.render(scale=scale).to_pil()
        if box:
            left, bottom, right, top = box
            image = image.crop((int(left * scale), int((page_h - top) * scale),
                                int(right * scale), int((page_h - bottom) * scale)))
        buf = io.BytesIO()
        image.save(buf, format="PNG", optimize=True)
        p.close()
    finally:
        pdf.close()
    png = buf.getvalue()
    cache.write_bytes(png)
    return png

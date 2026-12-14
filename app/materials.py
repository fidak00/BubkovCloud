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

from pypdf import PdfReader, PdfWriter

from app import config

ID_RE = re.compile(r"^[a-f0-9]{32}$")
MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_MERGED_PDF_BYTES = 150 * 1024 * 1024
MAX_MERGED_TEXT = 600_000  # spolu pre všetky dokumenty; pri väčšom sa každému ubere rovnaký podiel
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
        except Exception:
            return 0

    try:
        return walk(page.get("/Resources"))
    except Exception:
        return 0


def analyze(data: bytes) -> dict:
    reader = PdfReader(io.BytesIO(data))
    page_texts, image_pages, scanned_pages, images = [], [], [], 0
    for n, page in enumerate(reader.pages, start=1):
        try:
            text = (page.extract_text() or "").strip()
        except Exception:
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


def merge(items: list[tuple[str, str]]) -> dict:
    """Spojí viac nahratých PDF do jedného materiálu (poradie ostáva).

    items = [(material_id, názov súboru), …]. Spojené PDF má súvislé číslovanie strán,
    takže Gemini vie čítať obrázky aj skeny zo všetkých dokumentov naraz a náhľady
    strán fungujú rovnako ako pri jednom PDF. Meta obsahuje „parts“ – ktorý dokument
    zaberá ktoré strany.
    """
    if len(items) < 2:
        raise ValueError("Na spojenie treba aspoň dva dokumenty.")
    key = "|".join(f"{mid}:{name}" for mid, name in items)
    merged_id = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    try:
        meta_path = _path(merged_id, ".json")
        if meta_path.exists():
            return {**json.loads(meta_path.read_text(encoding="utf-8")),
                    "text": _path(merged_id, ".txt").read_text(encoding="utf-8")}

        writer = PdfWriter()
        readers, parts, texts = [], [], []
        images, scanned_pages, image_pages, offset = 0, 0, [], 0
        for mid, name in items:
            meta = get_meta(mid)
            reader = PdfReader(io.BytesIO(get_pdf(mid)))
            readers.append(reader)  # musia žiť, kým sa nezapíše výsledok
            for page in reader.pages:
                writer.add_page(page)
            pages = meta["pages"]
            text = _path(mid, ".txt").read_text(encoding="utf-8")
            # čísla strán v texte posuň o strany predchádzajúcich dokumentov
            text = re.sub(r"\[strana (\d+)\]",
                          lambda m, o=offset: f"[strana {int(m.group(1)) + o}]", text)
            parts.append({"id": mid, "filename": name, "start": offset + 1, "end": offset + pages})
            texts.append(text)
            images += meta.get("images", 0)
            scanned_pages += meta.get("scanned_pages", 0)
            image_pages += [n + offset for n in meta.get("image_pages", [])]
            offset += pages
    except KeyError as exc:
        raise ValueError("Niektorý z dokumentov už nie je uložený – nahraj ho znova.") from exc

    total_chars = sum(len(t) for t in texts)
    ratio = min(1.0, MAX_MERGED_TEXT / total_chars) if total_chars else 1.0
    blocks = []
    for i, (part, text) in enumerate(zip(parts, texts), start=1):
        head = (f"===== Dokument {i} z {len(parts)}: {part['filename']} "
                f"(strany {part['start']}–{part['end']}) =====")
        blocks.append(f"{head}\n{text[:int(len(text) * ratio)]}".rstrip())
    text = "\n\n".join(blocks)

    buf = io.BytesIO()
    writer.write(buf)
    data = buf.getvalue()
    if len(data) > MAX_MERGED_PDF_BYTES:
        raise ValueError("Spolu sú dokumenty väčšie ako 150 MB.")
    first = parts[0]["filename"]
    meta = {"id": merged_id, "filename": f"{first} +{len(parts) - 1}", "size": len(data),
            "pages": offset, "images": images, "image_pages": image_pages,
            "scanned_pages": scanned_pages, "scanned": offset > 0 and scanned_pages >= max(1, offset // 2),
            "chars": total_chars, "parts": parts}
    _path(merged_id, ".pdf").write_bytes(data)
    _path(merged_id, ".txt").write_text(text, encoding="utf-8")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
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
    except Exception:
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

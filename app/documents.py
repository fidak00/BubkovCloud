"""Čítanie textu z ďalších formátov: TXT/MD (správne kódovanie), Word a PowerPoint.

Word (.docx) a PowerPoint (.pptx) sú ZIP archívy s XML – text vytiahneme
priamo, bez ďalších knižníc. Snímky sa označia [snímka N], aby AI vedela
povedať, odkiaľ otázka je.
"""

from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree as ET

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
MAX_UNZIPPED = 80 * 1024 * 1024  # ochrana pred „zip bombou“


def decode_text(data: bytes) -> str:
    """UTF-8 (aj s BOM), inak Windows-1250 – typické pre slovenské súbory z Windows."""
    for enc in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    try:
        return data.decode("cp1250")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="replace")


def _open_zip(data: bytes) -> zipfile.ZipFile:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("Súbor je poškodený alebo to nie je dokument Office.") from exc
    if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
        raise ValueError("Dokument je príliš veľký.")
    return z


def docx_text(data: bytes) -> str:
    z = _open_zip(data)
    try:
        root = ET.fromstring(z.read("word/document.xml"))
    except (KeyError, ET.ParseError) as exc:
        raise ValueError("Wordový dokument sa nepodarilo prečítať.") from exc
    paras = []
    for p in root.iter(f"{_W}p"):
        parts = []
        for node in p.iter():
            if node.tag == f"{_W}t" and node.text:
                parts.append(node.text)
            elif node.tag == f"{_W}tab":
                parts.append("\t")
            elif node.tag in (f"{_W}br", f"{_W}cr"):
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            paras.append(line)
    return "\n\n".join(paras)


def pptx_text(data: bytes) -> tuple[str, int]:
    z = _open_zip(data)
    names = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
    names.sort(key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))
    slides = []
    for i, name in enumerate(names, start=1):
        try:
            root = ET.fromstring(z.read(name))
        except ET.ParseError:
            continue
        lines = []
        for para in root.iter(f"{_A}p"):
            line = "".join(t.text or "" for t in para.iter(f"{_A}t")).strip()
            if line:
                lines.append(line)
        # poznámky prednášajúceho často obsahujú to najdôležitejšie
        notes = f"ppt/notesSlides/notesSlide{name.rsplit('slide', 1)[1]}"
        if notes in z.namelist():
            try:
                nroot = ET.fromstring(z.read(notes))
                note = " ".join((t.text or "").strip() for t in nroot.iter(f"{_A}t")).strip()
                note = re.sub(r"\s*\d+\s*$", "", note)  # číslo snímky na konci poznámok
                if len(note) > 3:
                    lines.append(f"Poznámky: {note}")
            except ET.ParseError:
                pass
        if lines:
            slides.append(f"[snímka {i}]\n" + "\n".join(lines))
    return "\n\n".join(slides), len(names)

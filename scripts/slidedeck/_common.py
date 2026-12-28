"""Shared helpers for the slidedeck pipeline: .potx handling and PowerPoint COM rendering.

- python-pptx cannot open a .potx directly (its content type is the *template* one), so
  ``open_presentation`` patches the content type in a temporary copy.
- ``render_pngs`` renders a deck through PowerPoint COM (ExportAsFixedFormat -> PDF) and then
  PyMuPDF (PDF -> PNG). PowerPoint is ALWAYS quit in a ``finally`` and the process is
  verified/killed if it survives, so no orphan POWERPNT.EXE is left behind.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path

EMU_PER_INCH = 914400
log = logging.getLogger(__name__)

_TEMPLATE_CT = "application/vnd.openxmlformats-officedocument.presentationml.template.main+xml"
_PRESENTATION_CT = "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"


REPO_ROOT = Path(__file__).resolve().parents[2]
OFFICIAL_TEMPLATE = REPO_ROOT / "Slidedecks" / "template" / "Updated_PowerPoint Corporate_EN2.potx"
ENRICHED_TEMPLATE = REPO_ROOT / "Slidedecks" / "template" / "Corporate_EN2_enriched.potx"
TITLE2_SUFFIX = "_Title_2Lines"  # layout name suffix of the taller-title variants
TITLE_ONE_LINE_MAX_CHARS = 45    # a 34 pt title of about this many characters fits one line


def default_template() -> Path:
    """The enriched template if present, else the official one."""
    return ENRICHED_TEMPLATE if ENRICHED_TEMPLATE.exists() else OFFICIAL_TEMPLATE


def emu_to_in(v) -> float | None:
    return None if v is None else round(int(v) / EMU_PER_INCH, 3)


def potx_to_pptx(src: str | os.PathLike, dst: str | os.PathLike) -> Path:
    """Copy ``src`` (.potx or .pptx) to ``dst`` with the main part content type set to a
    presentation, so python-pptx and PowerPoint both treat it as a normal deck."""
    src, dst = Path(src), Path(dst)
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(_TEMPLATE_CT.encode(), _PRESENTATION_CT.encode())
            zout.writestr(item, data)
    return dst


def open_presentation(path: str | os.PathLike):
    """Open a .pptx/.potx with python-pptx. A .potx is patched into a temp copy first."""
    from pptx import Presentation

    path = Path(path)
    if path.suffix.lower() in (".potx", ".potm"):
        tmpdir = Path(tempfile.mkdtemp(prefix="slidedeck_"))
        try:
            tmp = potx_to_pptx(path, tmpdir / (path.stem + ".pptx"))
            return Presentation(str(tmp))  # fully loaded into memory
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)
    return Presentation(str(path))


def ensure_pptx_copy(path: str | os.PathLike, tmpdir: Path) -> Path:
    """Return a .pptx path PowerPoint can open as a normal deck (patching a .potx)."""
    path = Path(path)
    if path.suffix.lower() in (".potx", ".potm"):
        return potx_to_pptx(path, tmpdir / (path.stem + ".pptx"))
    return path


# --------------------------------------------------------------------------- COM rendering

class RenderError(RuntimeError):
    pass


def _parse_tasklist_csv(raw: bytes | None) -> set[int]:
    """PIDs of POWERPNT.EXE in ``tasklist /FO CSV /NH`` output.

    The output is OEM-code-page text (cp850 on a French Windows) and the "no task" notice
    contains accented bytes (0xFF, 0x83, 0x8A, 0x82). ``text=True`` decoded it with the locale
    codec; under Python UTF-8 mode (PYTHONUTF8=1) that raised UnicodeDecodeError in the reader
    thread and left ``stdout`` as None. Only the image name and the PID matter, and both are
    ASCII, so the bytes are decoded as ASCII with replacement, whatever the code page.
    """
    if not raw:
        return set()
    pids = set()
    for line in raw.decode("ascii", errors="replace").splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[0].strip('"').upper() == "POWERPNT.EXE":
            try:
                pids.add(int(parts[1]))
            except ValueError:
                pass
    return pids


def _powerpoint_pids() -> set[int]:
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq POWERPNT.EXE", "/FO", "CSV", "/NH"],
            capture_output=True, timeout=30,
        ).stdout
    except Exception:
        return set()
    return _parse_tasklist_csv(out)

@contextmanager
def powerpoint_app():
    """Start a private PowerPoint instance; always Quit it and kill it if it lingers."""
    try:
        import pythoncom
        import win32com.client
    except ImportError as exc:  # pragma: no cover - non-Windows
        raise RenderError("pywin32 is required for PowerPoint rendering") from exc
    pythoncom.CoInitialize()
    before = _powerpoint_pids()
    app = None
    try:
        app = win32com.client.DispatchEx("PowerPoint.Application")
        try:
            app.DisplayAlerts = 0  # ppAlertsNone
        except Exception:
            pass
        yield app
    finally:
        if app is not None:
            try:
                app.Quit()
            except Exception as exc:
                # Quit/close must never mask the caller's result or create a failure: log and
                # carry on; the PID check below kills any survivor.
                # Note: PowerPoint drops the RPC connection while Quit (or the last proxy
                # release) is in flight, so COM raises and handles a first-chance SEH exception
                # 0x80010108 (RPC_E_DISCONNECTED). Python sees no error, but faulthandler (on by
                # default under pytest) prints it as "Windows fatal exception". It is benign:
                # the process exits 0 and the tests check the real outcome.
                log.warning("PowerPoint Quit failed (%s: %s)", type(exc).__name__, exc)
        app = None
        import gc
        import time
        gc.collect()
        pythoncom.CoUninitialize()
        # Verify: any POWERPNT.EXE we started that is still alive gets killed.
        for _ in range(10):
            leftover = _powerpoint_pids() - before
            if not leftover:
                break
            time.sleep(0.5)
        for pid in _powerpoint_pids() - before:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)


def export_pdf(pptx_path: str | os.PathLike, pdf_path: str | os.PathLike) -> Path:
    """Export a deck to PDF through PowerPoint COM."""
    pptx_path = Path(pptx_path).resolve()
    pdf_path = Path(pdf_path).resolve()
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if pdf_path.exists():
        pdf_path.unlink()
    with powerpoint_app() as app:
        pres = None
        try:
            # ReadOnly, Untitled, WithWindow
            pres = app.Presentations.Open(str(pptx_path), True, False, False)
            # ExportAsFixedFormat needs many optional COM args under late binding;
            # SaveAs(..., ppSaveAsPDF=32) is the reliable equivalent.
            pres.SaveAs(str(pdf_path), 32)
        except Exception as exc:
            raise RenderError(f"PowerPoint COM export failed for {pptx_path}: {exc}") from exc
        finally:
            if pres is not None:
                try:
                    pres.Close()
                except Exception as exc:
                    log.warning("PowerPoint presentation Close failed (%s: %s)", type(exc).__name__, exc)
    if not pdf_path.exists():
        raise RenderError(f"PowerPoint produced no PDF for {pptx_path}")
    return pdf_path


def pdf_to_pngs(pdf_path: str | os.PathLike, out_dir: str | os.PathLike, dpi: int = 110,
                prefix: str = "slide") -> list[Path]:
    import pymupdf

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pngs: list[Path] = []
    with pymupdf.open(str(pdf_path)) as doc:
        for i, page in enumerate(doc, start=1):
            p = out_dir / f"{prefix}_{i:02d}.png"
            page.get_pixmap(dpi=dpi).save(str(p))
            pngs.append(p)
    return pngs


def render_pngs(pptx_path, out_dir, dpi: int = 110, prefix: str = "slide") -> list[Path]:
    """Render every slide of ``pptx_path`` to PNG (PowerPoint COM -> PDF -> PyMuPDF)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="slidedeck_render_"))
    try:
        src = ensure_pptx_copy(pptx_path, tmpdir)
        pdf = export_pdf(src, tmpdir / "deck.pdf")
        return pdf_to_pngs(pdf, out_dir, dpi=dpi, prefix=prefix)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def contact_sheet(pngs: list[Path], out_path: str | os.PathLike, cols: int = 3,
                  thumb_w: int = 560, labels: list[str] | None = None) -> Path:
    """Tile PNGs into one contact sheet (Pillow)."""
    from PIL import Image, ImageDraw

    if not pngs:
        raise RenderError("no images for contact sheet")
    imgs = [Image.open(p).convert("RGB") for p in pngs]
    ratio = imgs[0].height / imgs[0].width
    tw, th = thumb_w, int(thumb_w * ratio)
    label_h = 22 if labels else 0
    pad = 10
    rows = (len(imgs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tw + pad) + pad, rows * (th + label_h + pad) + pad), (235, 235, 235))
    draw = ImageDraw.Draw(sheet)
    for i, im in enumerate(imgs):
        r, c = divmod(i, cols)
        x = pad + c * (tw + pad)
        y = pad + r * (th + label_h + pad)
        sheet.paste(im.resize((tw, th)), (x, y + label_h))
        if labels:
            draw.text((x, y + 4), labels[i][:80], fill=(20, 20, 20))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)
    return out_path


# --------------------------------------------------------------------------- theme

def read_theme(prs) -> dict:
    """Theme name, major/minor fonts and colour scheme of the first slide master.

    ``palette`` lists the scheme colour slot names (accent1..) with DISTINCT rgb values, in order,
    so charts can cycle through genuinely different theme colours.
    """
    from lxml import etree

    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    master = prs.slide_masters[0]
    theme_part = None
    for rel in master.part.rels.values():
        if rel.reltype.endswith("/theme"):
            theme_part = rel.target_part
            break
    if theme_part is None:
        return {"name": None, "fonts": {}, "colors": {}, "palette": []}
    root = etree.fromstring(theme_part.blob)
    colors: dict[str, str] = {}
    scheme = root.find(".//a:clrScheme", ns)
    if scheme is not None:
        for child in scheme:
            slot = etree.QName(child).localname
            inner = child[0] if len(child) else None
            if inner is None:
                continue
            val = inner.get("val") if etree.QName(inner).localname == "srgbClr" else inner.get("lastClr")
            if val:
                colors[slot] = val.upper()
    fonts = {}
    fs = root.find(".//a:fontScheme", ns)
    if fs is not None:
        for kind, key in (("majorFont", "major"), ("minorFont", "minor")):
            el = fs.find(f"a:{kind}/a:latin", ns)
            fonts[key] = el.get("typeface") if el is not None else None
    seen: set[str] = set()
    palette: list[str] = []
    for slot in ("accent1", "accent2", "accent3", "accent4", "accent5", "accent6"):
        rgb = colors.get(slot)
        if rgb and rgb not in seen:
            seen.add(rgb)
            palette.append(slot)
    return {"name": root.get("name"), "fonts": fonts, "colors": colors, "palette": palette}


# --------------------------------------------------------------------------- placeholder roles

def _ptype_name(ph) -> str:
    t = ph.placeholder_format.type
    return str(t).split(".")[-1].split(" ")[0] if t is not None else "NONE"


def layout_roles(layout) -> list[dict]:
    """Classify every placeholder of a layout into a role.

    roles: title, subtitle, number, picture, chart, table, source, heading, content, footer.
    ``heading`` = small body placeholder (column heading), ``content`` = big body placeholder.
    Sorted in reading order (top, left). Works on python-pptx layout objects.
    """
    items = []
    for ph in layout.placeholders:
        pf = ph.placeholder_format
        tname = _ptype_name(ph)
        prompt = ph.text_frame.text.strip().lower() if ph.has_text_frame else ""
        h_in = (ph.height or 0) / EMU_PER_INCH
        w_in = (ph.width or 0) / EMU_PER_INCH
        if tname in ("FOOTER", "DATE", "SLIDE_NUMBER"):
            role = "footer"
        elif tname in ("TITLE", "CENTER_TITLE"):
            role = "title"
        elif tname == "SUBTITLE":
            role = "subtitle"
        elif tname == "PICTURE":
            role = "picture"
        elif tname == "CHART":
            role = "chart"
        elif tname == "TABLE":
            role = "table"
        elif ph.name.lower().startswith("source") or prompt.startswith("source"):
            role = "source"  # dedicated source-line placeholder (enriched template, body idx 40)
        elif "subtitle" in prompt:
            role = "subtitle"
        elif "title" in prompt:
            role = "title"
        elif prompt.rstrip(".").strip() in ("xx", "x", "00", "01", "number") or prompt in ("xx.", "xx"):
            role = "number"
        elif h_in < 0.8:
            role = "heading"
        else:
            role = "content"
        items.append({
            "idx": pf.idx, "role": role, "type": tname, "name": ph.name, "shape": ph,
            "left": ph.left, "top": ph.top, "width": ph.width, "height": ph.height,
            "prompt": ph.text_frame.text.strip()[:60] if ph.has_text_frame else "",
            "area": w_in * h_in,
        })
    # a layout may have several "title"-by-prompt placeholders and no real title: keep first only
    items.sort(key=lambda d: (round((d["top"] or 0) / 91440), d["left"] or 0))
    return items

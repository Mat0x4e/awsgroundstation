#!/usr/bin/env python
"""Build a deck by FILLING a corporate template's real layouts and placeholders.

    python scripts/slidedeck/build_deck.py Slidedecks/storyboards/example.json \
        --template "Slidedecks/template/Updated_PowerPoint Corporate_EN2.potx" \
        -o Slidedecks/_build/example.pptx

    # change text inside an existing deck's placeholders without rebuilding it
    python scripts/slidedeck/build_deck.py --edit Slidedecks/_build/example.pptx edits.json -o out.pptx

Never draws free text boxes. Content with no placeholder to hold it is an error (exit 2).
See Slidedecks/storyboards/README.md for the storyboard format.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pptx.chart.data import CategoryChartData  # noqa: E402
from pptx.dml.color import RGBColor  # noqa: E402,F401
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION  # noqa: E402
from pptx.enum.dml import MSO_THEME_COLOR  # noqa: E402
from pptx.util import Emu, Inches, Pt  # noqa: E402

from scripts.slidedeck._common import (  # noqa: E402
    EMU_PER_INCH, TITLE2_SUFFIX, default_template, layout_roles, open_presentation, read_theme,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCE_STRIP = Inches(0.32)
SOURCE_PT = 10
TBD = "[TBD]"

THEME_COLOR = {
    "accent1": MSO_THEME_COLOR.ACCENT_1, "accent2": MSO_THEME_COLOR.ACCENT_2,
    "accent3": MSO_THEME_COLOR.ACCENT_3, "accent4": MSO_THEME_COLOR.ACCENT_4,
    "accent5": MSO_THEME_COLOR.ACCENT_5, "accent6": MSO_THEME_COLOR.ACCENT_6,
}
CHART_TYPES = {
    "column": XL_CHART_TYPE.COLUMN_CLUSTERED, "bar": XL_CHART_TYPE.BAR_CLUSTERED,
    "stacked_column": XL_CHART_TYPE.COLUMN_STACKED, "stacked_bar": XL_CHART_TYPE.BAR_STACKED,
    "line": XL_CHART_TYPE.LINE_MARKERS, "pie": XL_CHART_TYPE.PIE,
}
CONTENT_KEYS = ("body", "chart", "table", "picture", "diagram")


class BuildError(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("\n".join(errors))
        self.errors = errors


# --------------------------------------------------------------------------- text helpers

_BOLD = re.compile(r"\*\*(.+?)\*\*")


def _add_runs(p, text: str) -> None:
    """Add runs to paragraph ``p``; **bold** segments become bold runs (Lead-in: support)."""
    pos = 0
    for m in _BOLD.finditer(text):
        if m.start() > pos:
            p.add_run().text = text[pos:m.start()]
        r = p.add_run()
        r.text = m.group(1)
        r.font.bold = True
        pos = m.end()
    if pos < len(text) or not text:
        p.add_run().text = text[pos:]


def _items(content) -> list[tuple[str, int]]:
    """Normalise str | list[str|{text,level}] to [(text, level)]."""
    if content is None:
        return []
    if isinstance(content, str):
        return [(line, 0) for line in content.split("\n")]
    out = []
    for it in content:
        if isinstance(it, str):
            out.append((it, 0))
        elif isinstance(it, dict) and "text" in it:
            out.append((str(it["text"]), int(it.get("level", 0))))
        else:
            raise ValueError(f"bad text item: {it!r}")
    return out


def set_text(ph, content) -> None:
    tf = ph.text_frame
    tf.clear()
    first = True
    for text, level in _items(content):
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        if level:
            p.level = level
        _add_runs(p, text)


def replace_text_keep_format(ph, text: str) -> None:
    """Replace a placeholder's text keeping the first run's formatting (edit mode)."""
    tf = ph.text_frame
    paras = tf.paragraphs
    runs = paras[0].runs if paras else []
    if not runs or "**" in text or "\n" in text:
        set_text(ph, text)
        return
    runs[0].text = text
    for r in runs[1:]:
        r._r.getparent().remove(r._r)
    for p in paras[1:]:
        p._p.getparent().remove(p._p)


def _no_bullet(p) -> None:
    from pptx.oxml.ns import qn
    pPr = p._p.get_or_add_pPr()
    pPr.set("marL", "0")
    pPr.set("indent", "0")
    for child in list(pPr):
        if child.tag in (qn("a:buNone"), qn("a:buChar"), qn("a:buAutoNum")):
            pPr.remove(child)
    from lxml import etree
    pPr.insert(0, etree.SubElement(pPr, qn("a:buNone")))


def _source_text(text: str) -> str:
    t = text.strip()
    return t if re.match(r"(?i)^sources?\b", t) else f"Source: {t}"


def write_source(ph, text: str, append: bool) -> None:
    tf = ph.text_frame
    if append and tf.text.strip():
        p = tf.add_paragraph()
    else:
        tf.clear()
        p = tf.paragraphs[0]
    r = p.add_run()
    r.text = _source_text(text)
    r.font.size = Pt(SOURCE_PT)
    _no_bullet(p)


# --------------------------------------------------------------------------- slide helpers

def drop_all_slides(prs) -> None:
    lst = prs.slides._sldIdLst
    for sldId in list(lst):
        prs.part.drop_rel(sldId.rId)
        lst.remove(sldId)


def _remove_shape(shape) -> None:
    shape._element.getparent().remove(shape._element)


def _fit_rect(img_w: int, img_h: int, l: int, t: int, w: int, h: int) -> tuple[int, int, int, int]:
    scale = min(w / img_w, h / img_h)
    nw, nh = int(img_w * scale), int(img_h * scale)
    return l + (w - nw) // 2, t + (h - nh) // 2, nw, nh


def _set_alt(shape, alt: str | None, name: str | None = None) -> None:
    el = shape._element
    cNvPr = el.xpath(".//p:cNvPr")[0]
    if alt:
        cNvPr.set("descr", alt)
    if name:
        cNvPr.set("name", name)


def _find_awsdac() -> str | None:
    for cand in (os.environ.get("AWSDAC"), shutil.which("awsdac"),
                 str(Path.home() / "tools" / "awsdac" / "awsdac.exe")):
        if cand and Path(cand).exists():
            return cand
    return None


def resolve_image(source: str, base_dir: Path) -> tuple[Path, str | None, str | None]:
    """Return (png_path, yaml_rel, png_rel). Renders awsdac YAML when the PNG is missing/stale.

    Convention (see .kiro/skills/render-awsdac-diagram): docs/diagrams/<x>.yaml ->
    docs/diagrams/out/<x>.png ; invoked as ``awsdac <yaml> -o <png> -f`` from the repo root.
    """
    src = Path(source)
    cands = [src] if src.is_absolute() else [REPO_ROOT / src, base_dir / src, Path.cwd() / src]
    path = next((c for c in cands if c.exists()), None)
    if path is None:
        raise FileNotFoundError(f"image/diagram source not found: {source}")
    ext = path.suffix.lower()
    if ext in (".yaml", ".yml"):
        png = path.parent / "out" / (path.stem + ".png")
        if (not png.exists()) or png.stat().st_mtime + 1 < path.stat().st_mtime:
            exe = _find_awsdac()
            if not exe:
                raise RuntimeError("awsdac not found on PATH (see .kiro/skills/render-awsdac-diagram)")
            png.parent.mkdir(parents=True, exist_ok=True)
            before = png.stat().st_mtime if png.exists() else 0
            try:
                # -f overwrites without prompting; stdin closed + timeout so it can never hang
                subprocess.run([exe, str(path), "-o", str(png), "-f"], cwd=str(REPO_ROOT),
                               stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=180, check=True)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(f"awsdac timed out rendering {path}") from exc
            except subprocess.CalledProcessError as exc:
                raise RuntimeError(f"awsdac failed for {path}: {exc.stderr.strip()[:300]}") from exc
            if not png.exists() or png.stat().st_mtime <= before:
                raise RuntimeError(f"awsdac exited 0 but {png} was not written")
        return png, _rel(path), _rel(png)
    if ext == ".svg":
        import pymupdf
        out = Path(tempfile.mkdtemp(prefix="slidedeck_svg_")) / (path.stem + ".png")
        with pymupdf.open(str(path)) as doc:
            doc[0].get_pixmap(dpi=200).save(str(out))
        return out, None, None
    return path, None, _rel(path)


def _rel(p: Path) -> str:
    try:
        return p.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(p)


# --------------------------------------------------------------------------- builders

class SlideBuilder:
    def __init__(self, prs, theme: dict, slide, spec: dict, n: int, base_dir: Path):
        self.prs, self.theme, self.slide, self.spec, self.n = prs, theme, slide, spec, n
        self.base_dir = base_dir
        self.errors: list[str] = []
        self.roles = layout_roles(slide.slide_layout)
        self.filled: set[int] = set()
        self.host = None  # content placeholder consumed by a chart/table/picture (for source strip)
        self.host_box: tuple[int, int, int, int] | None = None
        self.needs_source = False

    def err(self, msg: str) -> None:
        self.errors.append(f"slide {self.n} ({self.spec.get('layout')}): {msg}")

    def ph(self, idx: int):
        for p in self.slide.placeholders:
            if p.placeholder_format.idx == idx:
                return p
        return None

    def by_role(self, role: str) -> list[dict]:
        return [r for r in self.roles if r["role"] == role and r["idx"] not in self.filled]

    def main_content(self) -> dict | None:
        c = self.by_role("content")
        return max(c, key=lambda r: r["area"]) if c else None

    # ---- simple text roles
    def fill_role(self, key: str, role: str, value) -> None:
        cands = self.by_role(role)
        if not cands:
            self.err(f"'{key}' given but the layout has no {role} placeholder "
                     f"(placeholders: {[(r['idx'], r['role']) for r in self.roles]})")
            return
        r = cands[0]
        set_text(self.ph(r["idx"]), value)
        self.filled.add(r["idx"])

    def fill_headings(self, values: list) -> None:
        cands = self.by_role("heading")
        if len(values) > len(cands):
            self.err(f"{len(values)} headings but layout has {len(cands)} heading placeholders")
        for v, r in zip(values, cands):
            set_text(self.ph(r["idx"]), v)
            self.filled.add(r["idx"])

    # ---- content objects
    def place(self, kind: str, value, target: dict | None = None) -> None:
        if isinstance(value, (str, list)) and kind == "body":
            target = target or self.main_content()
            if not target:
                self.err("'body' given but the layout has no content placeholder")
                return
            set_text(self.ph(target["idx"]), value)
            self.filled.add(target["idx"])
            return
        if kind in ("picture", "diagram"):
            pics = self.by_role("picture")
            tgt = target or (pics[0] if pics else self.main_content())
            if not tgt:
                self.err(f"'{kind}' given but the layout has no picture or content placeholder")
                return
            self._insert_picture(kind, value, tgt)
            return
        native = self.by_role(kind) if kind in ("chart", "table") else []
        tgt = target or (native[0] if native else self.main_content())
        if not tgt:
            self.err(f"'{kind}' given but the layout has no {kind} or content placeholder")
            return
        if kind == "chart":
            self._insert_chart(value, tgt)
        elif kind == "table":
            self._insert_table(value, tgt)
        elif kind == "body":  # dict body = {"bullets": [...]}
            set_text(self.ph(tgt["idx"]), value.get("bullets") or value.get("text"))
            self.filled.add(tgt["idx"])

    def _consume(self, tgt: dict, keep_for_source: bool) -> tuple[int, int, int, int]:
        ph = self.ph(tgt["idx"])
        box = (ph.left, ph.top, ph.width, ph.height)
        self.filled.add(tgt["idx"])
        if keep_for_source:
            self.host, self.host_box = ph, box
        else:
            _remove_shape(ph)
        return box

    def _object_box(self, box):
        l, t, w, h = box
        return l, t, w, h - SOURCE_STRIP

    def _insert_picture(self, kind: str, v: dict, tgt: dict) -> None:
        from PIL import Image
        try:
            png, yaml_rel, png_rel = resolve_image(v["source"] if kind == "diagram" else v["path"],
                                                   self.base_dir)
        except Exception as exc:  # noqa: BLE001
            self.err(f"{kind}: {exc}")
            return
        fit = True if kind == "diagram" else v.get("fit", "crop") == "fit"
        alt = v.get("alt") or (f"Architecture diagram: {Path(png).stem}" if kind == "diagram" else None)
        if not alt:
            self.err("picture needs an 'alt' text")
            return
        with Image.open(png) as im:
            iw, ih = im.size
        ph = self.ph(tgt["idx"])
        name = None
        if kind == "diagram":
            name = f"diagram:{yaml_rel or ''}|{png_rel or ''}"
        if tgt["role"] == "picture":
            box = (ph.left, ph.top, ph.width, ph.height)
            pic = ph.insert_picture(str(png))
            if fit:
                pic.crop_left = pic.crop_right = pic.crop_top = pic.crop_bottom = 0
                l, t, w, h = _fit_rect(iw, ih, *box)
                pic.left, pic.top, pic.width, pic.height = l, t, w, h
            self.filled.add(tgt["idx"])
        else:
            # with a source line the consumed body placeholder is kept and shrunk to a strip
            keep = bool(self.spec.get("source"))
            box = self._consume(tgt, keep_for_source=keep)
            l, t, w, h = self._object_box(box) if keep else box
            if fit:
                l, t, w, h = _fit_rect(iw, ih, l, t, w, h)
                pic = self.slide.shapes.add_picture(str(png), l, t, w, h)
            else:
                pic = self.slide.shapes.add_picture(str(png), l, t)
                self._crop_to(pic, iw, ih, l, t, w, h)
        _set_alt(pic, alt, name)

    @staticmethod
    def _crop_to(pic, iw, ih, l, t, w, h) -> None:
        box_ratio, img_ratio = w / h, iw / ih
        if img_ratio > box_ratio:  # too wide: crop left/right
            c = (1 - box_ratio / img_ratio) / 2
            pic.crop_left = pic.crop_right = c
        else:
            c = (1 - img_ratio / box_ratio) / 2
            pic.crop_top = pic.crop_bottom = c
        pic.left, pic.top, pic.width, pic.height = l, t, w, h

    def _insert_chart(self, v: dict, tgt: dict) -> None:
        self.needs_source = True
        ctype = CHART_TYPES.get(v.get("type", "column"))
        if ctype is None:
            self.err(f"unknown chart type {v.get('type')!r}; use one of {sorted(CHART_TYPES)}")
            return
        for s in v.get("series", []):
            if len(s.get("values", [])) != len(v.get("categories", [])):
                self.err(f"chart series {s.get('name')!r}: values/categories length mismatch")
                return
        cd = CategoryChartData()
        cd.categories = v["categories"]
        for s in v["series"]:
            cd.add_series(s["name"], s["values"], s.get("number_format"))
        if tgt["role"] == "chart":  # native chart placeholder (enriched template): geometry from the layout
            gf = self.ph(tgt["idx"]).insert_chart(ctype, cd)
            self.filled.add(tgt["idx"])
        else:  # fallback: body placeholder geometry, source strip under it
            box = self._object_box(self._consume(tgt, keep_for_source=True))
            gf = self.slide.shapes.add_chart(ctype, *box, cd)
        chart = gf.chart
        chart.font.size = Pt(12)
        chart.has_title = bool(v.get("title"))
        if v.get("title"):
            chart.chart_title.text_frame.text = v["title"]
        is_pie = v.get("type") == "pie"
        chart.has_legend = is_pie or len(v["series"]) > 1
        if chart.has_legend:
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
        slots = self.theme["palette"] or ["accent1"]
        plot = chart.plots[0]
        for i, ser in enumerate(plot.series):
            color = THEME_COLOR[slots[i % len(slots)]]
            if is_pie:
                for j in range(len(v["categories"])):
                    pt = ser.points[j]
                    pt.format.fill.solid()
                    pt.format.fill.fore_color.theme_color = THEME_COLOR[slots[j % len(slots)]]
            elif v.get("type") == "line":
                ser.format.line.color.theme_color = color
                ser.format.line.width = Pt(2.5)
                ser.smooth = False
            else:
                ser.format.fill.solid()
                ser.format.fill.fore_color.theme_color = color
        if v.get("data_labels"):
            plot.has_data_labels = True
            plot.data_labels.font.size = Pt(12)
            if v.get("number_format"):
                plot.data_labels.number_format = v["number_format"]
                plot.data_labels.number_format_is_linked = False
        _set_alt(gf, v.get("alt") or v.get("title") or "Chart", "Chart")

    def _insert_table(self, v: dict, tgt: dict) -> None:
        self.needs_source = True
        cols, rows = v.get("columns", []), v.get("rows", [])
        if not cols or not rows or any(len(r) != len(cols) for r in rows):
            self.err("table needs 'columns' and 'rows' with equal row lengths")
            return
        n = len(rows) + 1
        if tgt["role"] == "table":  # native table placeholder (enriched template)
            ph = self.ph(tgt["idx"])
            l, t, w, h = ph.left, ph.top, ph.width, ph.height
            row_h = min(h // n, Inches(0.55))
            gf = ph.insert_table(n, len(cols))
            self.filled.add(tgt["idx"])
            gf.left, gf.top, gf.width, gf.height = l, t, w, row_h * n
        else:
            l, t, w, h = self._object_box(self._consume(tgt, keep_for_source=True))
            row_h = min(h // n, Inches(0.55))
            gf = self.slide.shapes.add_table(n, len(cols), l, t, w, row_h * n)
        tbl = gf.table
        tbl.first_row = True
        sz = 12 if n <= 9 else 11 if n <= 11 else 10
        weights = [min(40, max(8, max(len(str(c[i])) for c in [cols] + rows))) for i in range(len(cols))]
        total = sum(weights)
        acc = 0
        for i, wt in enumerate(weights):
            cw = int(w * wt / total) if i < len(cols) - 1 else w - acc
            tbl.columns[i].width = cw
            acc += cw
        for r_i in range(n):
            tbl.rows[r_i].height = row_h
            for c_i in range(len(cols)):
                raw = cols[c_i] if r_i == 0 else rows[r_i - 1][c_i]
                text = TBD if raw is None else str(raw)
                cell = tbl.cell(r_i, c_i)
                tf = cell.text_frame
                tf.clear()
                _add_runs(tf.paragraphs[0], text)
                for run in tf.paragraphs[0].runs:
                    run.font.size = Pt(sz)
        _set_alt(gf, v.get("alt") or "Table", "Table")

    # ---- source line
    def place_source(self, text: str) -> None:
        native = self.by_role("source")
        if native:  # dedicated source placeholder (enriched template)
            write_source(self.ph(native[0]["idx"]), text, append=False)
            self.filled.add(native[0]["idx"])
            return
        if self.host is not None:  # strip under the chart/table, inside the consumed placeholder
            l, t, w, h = self.host_box
            self.host.left, self.host.top = l, t + h - SOURCE_STRIP
            self.host.width, self.host.height = w, SOURCE_STRIP
            write_source(self.host, text, append=False)
            return
        free = [r for r in self.roles if r["role"] == "content" and r["idx"] not in self.filled]
        if free:
            r = max(free, key=lambda r: r["area"])
            write_source(self.ph(r["idx"]), text, append=False)
            self.filled.add(r["idx"])
            return
        used = [r for r in self.roles if r["role"] == "content" and r["idx"] in self.filled
                and self.ph(r["idx"]) is not None]
        if used:
            write_source(self.ph(max(used, key=lambda r: r["area"])["idx"]), text, append=True)
            return
        self.err("'source' given but there is no body placeholder to hold it")

    def finish(self) -> None:
        for p in list(self.slide.placeholders):
            idx = p.placeholder_format.idx
            if idx in self.filled:
                continue
            _remove_shape(p)  # unused (empty) placeholder


def _object_plus_text(sb: SlideBuilder, given: list[str]) -> bool:
    """body + one object is fine when the layout has BOTH a native placeholder for the object
    (chart / table / picture) and a text placeholder (e.g. Chart_Text, Picture with Caption)."""
    if len(given) != 2 or "body" not in given or not sb.main_content():
        return False
    other = next(k for k in given if k != "body")
    native_role = {"chart": "chart", "table": "table", "picture": "picture", "diagram": "picture"}[other]
    return bool(sb.by_role(native_role))


def resolve_layout_name(name: str, spec: dict, layouts_by_name: dict) -> str:
    """``title_lines: 2`` selects the taller-title variant (``<layout>_Title_2Lines``) if it exists."""
    if spec.get("title_lines") == 2 and not name.endswith(TITLE2_SUFFIX):
        return name + TITLE2_SUFFIX if (name + TITLE2_SUFFIX) in layouts_by_name else name
    return name


def build_slide(prs, theme, layouts_by_name, spec: dict, n: int, base_dir: Path, recommended) -> list[str]:
    name = spec.get("layout")
    if not name and spec.get("type"):
        name = (recommended.get(spec["type"]) or {}).get("layout")
        if not name:
            return [f"slide {n}: type {spec['type']!r} has no matching layout in this template"]
    if name and spec.get("title_lines") == 2:
        name = resolve_layout_name(name, spec, layouts_by_name)
    if name not in layouts_by_name:
        close = difflib.get_close_matches(str(name), list(layouts_by_name), n=4)
        return [f"slide {n}: unknown layout {name!r}. Closest: {close or 'none'}. "
                f"Available: {sorted(layouts_by_name)}"]
    spec = {**spec, "layout": name}
    slide = prs.slides.add_slide(layouts_by_name[name])
    sb = SlideBuilder(prs, theme, slide, spec, n, base_dir)

    for key, role in (("title", "title"), ("subtitle", "subtitle"), ("number", "number")):
        if spec.get(key) is not None:
            sb.fill_role(key, role, spec[key])
    if spec.get("headings"):
        sb.fill_headings(spec["headings"])

    given = [k for k in CONTENT_KEYS if spec.get(k) is not None]
    if spec.get("columns") is not None:
        if given:
            sb.err("use either 'columns' or one of body/chart/table/picture/diagram, not both")
        cols = sb.by_role("content")
        if len(spec["columns"]) > len(cols):
            sb.err(f"{len(spec['columns'])} columns but layout has {len(cols)} content placeholders")
        for val, r in zip(spec["columns"], cols):
            kind = next((k for k in ("chart", "table", "picture", "diagram") if isinstance(val, dict) and k in val), "body")
            sb.place(kind, val[kind] if kind != "body" and isinstance(val, dict) else val, target=r)
    elif len(given) > 1 and not _object_plus_text(sb, given):
        sb.err(f"more than one content object ({given}); give one, or use 'columns'")
    else:
        # picture/diagram first so a PICTURE placeholder is used before body takes the content ph
        for k in ("picture", "diagram", "chart", "table", "body"):
            if spec.get(k) is not None:
                sb.place(k, spec[k])
    if sb.needs_source and not spec.get("source"):
        sb.err("chart/table without 'source' (use \"[TBD]\" if not yet known)")
    if spec.get("source"):
        sb.place_source(spec["source"])
    if spec.get("notes"):
        slide.notes_slide.notes_text_frame.text = spec["notes"]
    sb.finish()
    return sb.errors


def build(storyboard_path: Path, template: Path | None, out: Path, keep_template_slides=False) -> None:
    sb = json.loads(storyboard_path.read_text(encoding="utf-8"))
    base_dir = storyboard_path.parent
    # precedence: --template flag > storyboard "template" > enriched template if present > official
    tpl = template or (Path(sb["template"]) if sb.get("template") else default_template())
    if not tpl.is_absolute() and not tpl.exists():
        for base in (REPO_ROOT, base_dir):
            if (base / tpl).exists():
                tpl = base / tpl
                break
    if not tpl.exists():
        raise BuildError([f"template not found: {tpl}"])
    slides = sb.get("slides")
    if not slides:
        raise BuildError(["storyboard has no 'slides'"])

    prs = open_presentation(tpl)
    theme = read_theme(prs)
    if not keep_template_slides:
        drop_all_slides(prs)
    layouts_by_name = {l.name: l for l in prs.slide_layouts}
    from scripts.slidedeck.inspect_template import _summarise, recommend
    recommended, _ = recommend([_summarise(l, i) for i, l in enumerate(prs.slide_layouts)])

    errors: list[str] = []
    for n, spec in enumerate(slides, start=1):
        errors += build_slide(prs, theme, layouts_by_name, spec, n, base_dir, recommended)
    if errors:
        raise BuildError(errors)
    deck = sb.get("deck", {})
    if deck.get("title"):
        prs.core_properties.title = deck["title"]
    if deck.get("author"):
        prs.core_properties.author = deck["author"]
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out))


# --------------------------------------------------------------------------- edit mode

def _all_text_frames(slide):
    for shp in slide.shapes:
        if shp.has_text_frame:
            yield shp.text_frame
        if getattr(shp, "has_table", False) and shp.has_table:
            for row in shp.table.rows:
                for cell in row.cells:
                    yield cell.text_frame


def edit_deck(deck: Path, edits_path: Path, out: Path) -> list[str]:
    from pptx import Presentation
    prs = Presentation(str(deck))
    edits = json.loads(edits_path.read_text(encoding="utf-8"))
    edits = edits["edits"] if isinstance(edits, dict) else edits
    errors: list[str] = []
    for i, e in enumerate(edits, start=1):
        targets = [e["slide"]] if "slide" in e else list(range(1, len(prs.slides) + 1))
        for sn in targets:
            if not 1 <= sn <= len(prs.slides):
                errors.append(f"edit {i}: slide {sn} out of range (deck has {len(prs.slides)})")
                continue
            slide = prs.slides[sn - 1]
            if "find" in e:
                hits = 0
                for tf in _all_text_frames(slide):
                    for p in tf.paragraphs:
                        for r in p.runs:
                            if e["find"] in r.text:
                                r.text = r.text.replace(e["find"], e["replace"])
                                hits += 1
                if not hits and "slide" in e:
                    errors.append(f"edit {i}: {e['find']!r} not found on slide {sn}")
            if "notes" in e:
                slide.notes_slide.notes_text_frame.text = e["notes"]
            if "placeholder" in e:
                key = e["placeholder"]
                if isinstance(key, int):
                    idx = key
                else:
                    roles = [r for r in layout_roles(slide.slide_layout) if r["role"] == key]
                    if not roles:
                        errors.append(f"edit {i}: slide {sn} layout has no {key!r} placeholder")
                        continue
                    idx = roles[0]["idx"]
                ph = next((p for p in slide.placeholders if p.placeholder_format.idx == idx), None)
                if ph is None or not ph.has_text_frame:
                    errors.append(f"edit {i}: slide {sn} has no text placeholder idx {idx}")
                    continue
                val = e.get("text", e.get("bullets"))
                if isinstance(val, str):
                    replace_text_keep_format(ph, val)
                else:
                    set_text(ph, val)
    if not errors:
        out.parent.mkdir(parents=True, exist_ok=True)
        prs.save(str(out))
    return errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("storyboard", nargs="?", help="storyboard JSON (build mode)")
    ap.add_argument("--template", help="template .potx/.pptx (default: storyboard 'template', else the "
                                       "enriched template if present, else the official one)")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--keep-template-slides", action="store_true")
    ap.add_argument("--edit", nargs=2, metavar=("DECK", "EDITS_JSON"),
                    help="edit text in an existing deck's placeholders instead of building")
    args = ap.parse_args(argv)
    try:
        if args.edit:
            errs = edit_deck(Path(args.edit[0]), Path(args.edit[1]), Path(args.out))
            if errs:
                raise BuildError(errs)
        else:
            if not args.storyboard:
                ap.error("storyboard is required unless --edit is used")
            build(Path(args.storyboard), Path(args.template) if args.template else None,
                  Path(args.out), args.keep_template_slides)
    except BuildError as exc:
        for e in exc.errors:
            print(f"ERROR: {e}", file=sys.stderr)
        print(f"build failed with {len(exc.errors)} error(s); nothing written", file=sys.stderr)
        return 2
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python
"""QA a built deck: structure checks from the file + a real PowerPoint render for your eyes.

    python scripts/slidedeck/qa_deck.py Slidedecks/_build/example.pptx
    python scripts/slidedeck/qa_deck.py deck.pptx --out-dir Slidedecks/_build/qa --no-render

Writes report.md / report.json, slide_NN.png and contact_sheet.png into --out-dir
(default Slidedecks/_build/qa/<deck-name>/). Exit code 1 if any ERROR, else 0.

Checks (ERROR unless noted): text overflow (WARN when tight or relying on autofit), off-slide
shapes, overlapping content shapes, free text boxes / template bypass, off-theme fonts and
colours, empty placeholders, lorem/TODO/[insert leftovers, text < 10 pt, action-title quality,
chart/table without a source line, missing speaker notes (WARN on cover/section/closing),
diagram PNG older than its awsdac YAML, [TBD] markers (WARN), picture/chart without alt text (WARN).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pptx import Presentation  # noqa: E402
from pptx.enum.shapes import MSO_SHAPE_TYPE  # noqa: E402
from lxml import etree  # noqa: E402

from scripts.slidedeck._common import (  # noqa: E402
    EMU_PER_INCH, TITLE2_SUFFIX, TITLE_ONE_LINE_MAX_CHARS, RenderError, contact_sheet, layout_roles,
    read_theme, render_pngs,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS = {"a": A, "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
      "c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
MIN_PT = 10
LEFTOVER = re.compile(r"lorem|ipsum|\bTODO\b|\bFIXME\b|\[insert|click to (edit|add|modify)|"
                      r"your (text|title) here|sample text|\bXXX\b", re.I)
NON_ACTION_LAYOUT = re.compile(r"cover|chapter|back_cover|title slide|section header|closing|thank", re.I)


@dataclass
class Finding:
    level: str  # ERROR | WARN
    slide: int  # 0 = deck-level
    check: str
    message: str


# --------------------------------------------------------------------------- font metrics

_FONT_CACHE: dict = {}
_FONT_DIRS = [Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/dejavu"),
              Path("/usr/share/fonts/truetype/msttcorefonts"), Path("/Library/Fonts")]


def _font_file(name: str | None, bold: bool) -> str | None:
    base = (name or "arial").lower().replace(" ", "")
    cands = [f"{base}bd.ttf" if bold else f"{base}.ttf", f"{base}b.ttf" if bold else f"{base}.ttf",
             "arialbd.ttf" if bold else "arial.ttf", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"]
    for c in cands:
        for d in _FONT_DIRS:
            if (d / c).exists():
                return str(d / c)
    return None


def text_width_pt(text: str, size_pt: float, bold: bool, font: str | None) -> float:
    from PIL import ImageFont
    key = (font, bold)
    if key not in _FONT_CACHE:
        f = _font_file(font, bold)
        _FONT_CACHE[key] = ImageFont.truetype(f, 100) if f else None
    pil = _FONT_CACHE[key]
    if pil is None:
        return len(text) * size_pt * 0.52
    return pil.getlength(text) * size_pt / 100.0


# --------------------------------------------------------------------------- style resolution

def _chain(ph) -> list:
    out, cur = [ph], ph
    for _ in range(3):
        base = getattr(cur, "_base_placeholder", None)
        if base is None:
            break
        out.append(base)
        cur = base
    return out


def _txstyle(prs, ph_type: str):
    master = prs.slide_masters[0]._element
    tag = "titleStyle" if ph_type in ("TITLE", "CENTER_TITLE") else "bodyStyle"
    return master.find(f".//p:txStyles/p:{tag}", NS)


def level_props(prs, ph, level: int) -> dict:
    """Resolve sz/lnSpc/spcBef/spcAft/marL for a paragraph level through slide>layout>master>txStyles."""
    props: dict = {}
    ph_type = str(ph.placeholder_format.type).split(".")[-1].split(" ")[0] if ph.is_placeholder else "OTHER"
    sources = []
    for shp in _chain(ph):
        ls = shp._element.find(".//a:lstStyle", NS)
        if ls is not None:
            sources.append(ls)
    ts = _txstyle(prs, ph_type)
    if ts is not None:
        sources.append(ts)
    for src in sources:
        lvl = src.find(f"a:lvl{level + 1}pPr", NS)
        if lvl is None:
            continue
        if "marL" not in props and lvl.get("marL") is not None:
            props["marL"] = int(lvl.get("marL"))
        d = lvl.find("a:defRPr", NS)
        if d is not None and "sz" not in props and d.get("sz"):
            props["sz"] = int(d.get("sz")) / 100
        e = lvl.find("a:lnSpc/a:spcPct", NS)
        if e is not None and "lnSpc" not in props:
            props["lnSpc"] = int(e.get("val")) / 100000
        for k in ("spcBef", "spcAft"):
            e = lvl.find(f"a:{k}/a:spcPts", NS)
            if e is not None and k not in props:
                props[k] = int(e.get("val")) / 100
    return props


def body_insets(ph) -> tuple[int, int, int, int, bool]:
    l, t, r, b, auto = 91440, 45720, 91440, 45720, False
    got = {}
    for shp in reversed(_chain(ph)):  # master first, slide last wins
        bp = shp._element.find(".//a:bodyPr", NS)
        if bp is None:
            continue
        for k in ("lIns", "tIns", "rIns", "bIns"):
            if bp.get(k) is not None:
                got[k] = int(bp.get(k))
        # "shrink on overflow" is inherited from the master but is only APPLIED by PowerPoint when the
        # text is edited in the UI. A file written by python-pptx has no fontScale, so it renders
        # unshrunk (verified by render). Only a slide-level fontScale counts as real shrinking.
        na = bp.find("a:normAutofit", NS)
        auto = bool(shp is _chain(ph)[0] and na is not None and na.get("fontScale"))
    return got.get("lIns", l), got.get("tIns", t), got.get("rIns", r), got.get("bIns", b), auto


def _run_size(prs, ph, p, run, props) -> float:
    if run is not None and run.font.size:
        return run.font.size.pt
    if p.font.size:
        return p.font.size.pt
    return props.get("sz", 18.0)


def estimate_text(prs, ph, theme_font) -> dict:
    """Estimate wrapped text height in a placeholder from font metrics."""
    li, ti, ri, bi, auto = body_insets(ph)
    width_pt = max(1.0, (ph.width - li - ri) / 12700)
    total, sizes, lines_total, first, last_aft = 0.0, [], 0, True, 0.0
    for p in ph.text_frame.paragraphs:
        text = "".join(r.text for r in p.runs)
        props = level_props(prs, ph, p.level)
        ppr = p._p.find("a:pPr", NS)
        marL = int(ppr.get("marL")) if ppr is not None and ppr.get("marL") is not None else props.get("marL", 0)
        avail = max(1.0, width_pt - marL / 12700)
        lnspc = props.get("lnSpc", 1.0)
        if not p.runs:
            continue
        toks = []
        for r in p.runs:
            sz = _run_size(prs, ph, p, r, props)
            sizes.append(sz)
            bold = bool(r.font.bold)
            fname = r.font.name or theme_font
            for tk in re.findall(r"\S+\s*|\s+", r.text):
                toks.append((tk, sz, bold, fname))
        cur, lines, maxsz, line_sizes = 0.0, 1, 0.0, []
        for tk, sz, bold, fname in toks:
            w = text_width_pt(tk, sz, bold, fname)
            w_nospace = text_width_pt(tk.rstrip(), sz, bold, fname)
            if cur > 0 and cur + w_nospace > avail:
                line_sizes.append(maxsz)
                lines += 1
                cur, maxsz = 0.0, 0.0
            if w_nospace > avail:  # a single word wider than the box is broken across lines
                extra = int(w_nospace // avail)
                for _ in range(extra):
                    line_sizes.append(sz)
                lines += extra
                w = w_nospace % avail
            cur += w
            maxsz = max(maxsz, sz)
        line_sizes.append(maxsz)
        lines_total += lines
        h = sum(s * 1.2 * lnspc for s in line_sizes)
        if not first:
            h += props.get("spcBef", 0)
        last_aft = props.get("spcAft", 0)
        h += last_aft
        total += h
        first = False
    total -= last_aft if lines_total else 0  # no spacing after the last paragraph
    one_line = (max(sizes) if sizes else 18) * 1.2
    box = (ph.height - ti - bi) / 12700
    return {"needed_pt": total, "box_pt": box, "one_line_pt": one_line, "lines": lines_total,
            "autofit": auto, "min_size": min(sizes) if sizes else None}


# --------------------------------------------------------------------------- the checks

def _is_title_slide(slide, idx: int, n: int) -> bool:
    name = slide.slide_layout.name
    if NON_ACTION_LAYOUT.search(name):
        return True
    return not any(r["role"] == "title" and r["type"] in ("TITLE",) for r in layout_roles(slide.slide_layout))


def _shape_text(shape) -> str:
    out = []
    if shape.has_text_frame:
        out.append(shape.text_frame.text)
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            for c in row.cells:
                out.append(c.text_frame.text)
    return "\n".join(out)


def _table_est_height(shape, theme_font) -> float:
    tbl = shape.table
    total = 0.0
    for r in tbl.rows:
        row_max = r.height / 12700
        for ci, cell in enumerate(r.cells):
            cw = tbl.columns[ci].width / 12700 - 14.4
            lines, size = 0, 18.0
            for p in cell.text_frame.paragraphs:
                runs = p.runs
                size = runs[0].font.size.pt if runs and runs[0].font.size else 18.0
                cur, n = 0.0, 1
                for tk in re.findall(r"\S+\s*", "".join(r.text for r in runs)):
                    w = text_width_pt(tk, size, False, theme_font)
                    if cur > 0 and cur + w > cw:
                        n += 1
                        cur = 0
                    cur += w
                lines += n
            row_max = max(row_max, lines * size * 1.2 + 7.2)
        total += row_max
    return total * 12700


ONE_LINE_TITLE_MAX_EMU = int(0.75 * EMU_PER_INCH)  # title boxes below this hold one 34 pt line


def two_line_hint(slide, layout_names: set[str]) -> str:
    """Recommendation text for a title that needs two lines."""
    name = slide.slide_layout.name
    variant = name + TITLE2_SUFFIX
    if variant in layout_names:
        return (f"use the two-line layout '{variant}' (storyboard: \"layout\": \"{variant}\" or "
                f"\"title_lines\": 2), or shorten the title")
    if name.endswith(TITLE2_SUFFIX):
        return "shorten the title: even the two-line layout holds two lines only"
    return ("shorten the title, or pick a layout with a taller title area "
            f"('<layout>{TITLE2_SUFFIX}' exists only in the enriched template: run enrich_template.py)")


def qa(deck: Path) -> list[Finding]:
    prs = Presentation(str(deck))
    theme = read_theme(prs)
    theme_fonts = {f for f in theme["fonts"].values() if f}
    body_font = theme["fonts"].get("minor")
    palette = set(theme["colors"].values())
    sw, sh = prs.slide_width, prs.slide_height
    findings: list[Finding] = []
    n_slides = len(prs.slides)
    layout_names = {l.name for l in prs.slide_layouts}
    add = lambda lvl, s, chk, msg: findings.append(Finding(lvl, s, chk, msg))  # noqa: E731

    for n, slide in enumerate(prs.slides, start=1):
        non_action = _is_title_slide(slide, n, n_slides)
        title_overflow = False
        content_boxes = []  # (name, l, t, w, h)
        slide_text = []
        has_chart_or_table = False
        has_diagram = False

        for shp in slide.shapes:
            st = shp.shape_type
            is_ph = shp.is_placeholder
            nm = shp.name
            # --- template bypass
            if not is_ph:
                if st == MSO_SHAPE_TYPE.TEXT_BOX:
                    add("ERROR", n, "template-bypass", f"free text box '{nm}': use a layout placeholder")
                elif st == MSO_SHAPE_TYPE.AUTO_SHAPE:
                    kind = "text" if shp.has_text_frame and shp.text_frame.text.strip() else "decorative"
                    add("ERROR" if kind == "text" else "WARN", n, "template-bypass",
                        f"free {kind} shape '{nm}' drawn on the slide")
                elif st in (MSO_SHAPE_TYPE.GROUP, MSO_SHAPE_TYPE.FREEFORM, MSO_SHAPE_TYPE.LINE):
                    add("WARN", n, "template-bypass", f"non-placeholder {st} '{nm}' on the slide")
            # --- geometry
            if shp.left is not None and shp.width is not None:
                tol = 9144
                if (shp.left < -tol or shp.top < -tol or shp.left + shp.width > sw + tol
                        or shp.top + shp.height > sh + tol):
                    add("ERROR", n, "off-slide", f"'{nm}' extends beyond the slide "
                        f"({shp.left/EMU_PER_INCH:.2f},{shp.top/EMU_PER_INCH:.2f},"
                        f"{shp.width/EMU_PER_INCH:.2f}x{shp.height/EMU_PER_INCH:.2f} in)")
            text = _shape_text(shp)
            slide_text.append(text)
            is_chart = getattr(shp, "has_chart", False) and shp.has_chart
            is_table = getattr(shp, "has_table", False) and shp.has_table
            is_pic = st == MSO_SHAPE_TYPE.PICTURE or (is_ph and shp._element.tag.endswith("}pic"))
            has_chart_or_table |= bool(is_chart or is_table)
            # --- empty placeholders
            if is_ph and shp._element.tag.endswith("}sp") and not text.strip():
                add("ERROR", n, "empty-placeholder", f"placeholder '{nm}' (idx {shp.placeholder_format.idx}) is empty")
            # --- text fit / size
            if is_ph and shp.has_text_frame and text.strip():
                est = estimate_text(prs, shp, body_font)
                allowed = max(est["box_pt"], est["one_line_pt"])
                if est["min_size"] is not None and est["min_size"] < MIN_PT:
                    add("ERROR", n, "font-size", f"'{nm}' text at {est['min_size']:.0f} pt (< {MIN_PT} pt)")
                over = est["needed_pt"] - allowed
                if over > 0.1 * est["one_line_pt"]:
                    lvl = "WARN" if est["autofit"] else "ERROR"
                    is_title_ph = str(shp.placeholder_format.type).split(".")[-1].split(" ")[0] in ("TITLE", "CENTER_TITLE")
                    hint = ""
                    two_line_only = False
                    if is_title_ph and not non_action:
                        title_overflow = True
                        hint = " - " + two_line_hint(slide, layout_names)
                        two_line_only = est["lines"] == 2 and (shp.height or 0) < ONE_LINE_TITLE_MAX_EMU
                    if two_line_only:
                        # a two-line title in a one-line title area: a WARN with the fix, not an ERROR
                        add("WARN", n, "title-length", f"title wraps to 2 lines at 34 pt in a one-line "
                            f"title area (about {TITLE_ONE_LINE_MAX_CHARS} characters fit one line)" + hint)
                    else:
                        add(lvl, n, "text-overflow", f"'{nm}' needs ~{est['needed_pt']:.0f} pt but has "
                            f"{allowed:.0f} pt ({est['lines']} lines)"
                            + (" - relies on autofit" if est["autofit"] else "") + hint)
                elif est["needed_pt"] > 0.92 * allowed and est["lines"] > 1:
                    add("WARN", n, "tight-fit", f"'{nm}' fills {est['needed_pt']/allowed:.0%} of its box")
            if is_ph and shp.has_text_frame and shp.text_frame.text.strip():
                content_boxes.append((nm, shp.left, shp.top, shp.width, shp.height))
            if is_table:
                est_h = _table_est_height(shp, body_font)
                content_boxes.append((nm, shp.left, shp.top, shp.width, max(shp.height, est_h)))
                if shp.top + est_h > sh - 0.4 * EMU_PER_INCH:
                    add("ERROR", n, "text-overflow", f"table '{nm}' grows to ~{est_h/EMU_PER_INCH:.1f} in and runs off the slide")
                for row in shp.table.rows:
                    for c in row.cells:
                        for p in c.text_frame.paragraphs:
                            for r in p.runs:
                                if r.font.size and r.font.size.pt < MIN_PT:
                                    add("ERROR", n, "font-size", f"table text at {r.font.size.pt:.0f} pt")
            elif is_chart or is_pic:
                content_boxes.append((nm, shp.left, shp.top, shp.width, shp.height))
            # --- alt text
            if is_chart or is_pic or is_table:
                descr = shp._element.xpath(".//p:cNvPr")[0].get("descr")
                if not descr:
                    add("WARN", n, "alt-text", f"'{nm}' has no alt text")
            # --- diagram freshness
            if is_pic and nm.startswith("diagram:"):
                has_diagram = True
                # awsdac labels are ~26 px tall in its PNG; estimate their size on the slide
                est_pt = 26 * (shp.width / 12700) / shp.image.size[0]
                if est_pt < MIN_PT:
                    add("WARN", n, "diagram-legibility", f"diagram labels render at ~{est_pt:.0f} pt "
                        f"(< {MIN_PT} pt): simplify the diagram or split it over two slides")
                yaml_rel, _, png_rel = nm[len("diagram:"):].partition("|")
                y = REPO_ROOT / yaml_rel if yaml_rel else None
                p = REPO_ROOT / png_rel if png_rel else None
                if y and y.exists() and p and p.exists():
                    if p.stat().st_mtime + 1 < y.stat().st_mtime:
                        add("ERROR", n, "stale-diagram", f"{png_rel} is older than {yaml_rel}: re-run awsdac and rebuild")
                    if hashlib.sha1(shp.image.blob).hexdigest() != hashlib.sha1(p.read_bytes()).hexdigest():
                        add("WARN", n, "stale-diagram", f"image embedded in the deck differs from {png_rel}: rebuild")
                elif y and not y.exists():
                    add("WARN", n, "stale-diagram", f"diagram source {yaml_rel} not found")

        # --- XML-level theme checks (fonts, colours, sizes), slide + chart parts
        xml_parts = [(slide._element, "slide")]
        for shp in slide.shapes:
            if getattr(shp, "has_chart", False) and shp.has_chart:
                xml_parts.append((shp.chart._chartSpace, "chart"))
        for el, kind in xml_parts:
            s = etree.tostring(el).decode("utf8")
            for face in set(re.findall(r'<a:latin typeface="([^"]*)"', s)):
                if face and not face.startswith("+") and face not in theme_fonts:
                    add("ERROR", n, "off-theme-font", f"{kind} uses font '{face}' (theme: {sorted(theme_fonts)})")
            for rgb in set(re.findall(r'<a:srgbClr val="([0-9A-Fa-f]{6})"', s)):
                if rgb.upper() not in palette:
                    add("ERROR", n, "off-theme-colour", f"{kind} uses colour #{rgb.upper()} which is not in the theme")
            if kind == "chart":
                for sz in re.findall(r'<a:defRPr[^>]*\bsz="(\d+)"', s) + re.findall(r'<a:rPr[^>]*\bsz="(\d+)"', s):
                    if int(sz) < MIN_PT * 100:
                        add("ERROR", n, "font-size", f"chart text at {int(sz)/100:.0f} pt (< {MIN_PT} pt)")

        # --- overlaps between content shapes
        for i in range(len(content_boxes)):
            for j in range(i + 1, len(content_boxes)):
                n1, l1, t1, w1, h1 = content_boxes[i]
                n2, l2, t2, w2, h2 = content_boxes[j]
                iw = min(l1 + w1, l2 + w2) - max(l1, l2)
                ih = min(t1 + h1, t2 + h2) - max(t1, t2)
                if iw > 0 and ih > 0:
                    frac = iw * ih / max(1, min(w1 * h1, w2 * h2))
                    if frac > 0.02:
                        add("ERROR" if frac > 0.15 else "WARN", n, "overlap",
                            f"'{n1}' and '{n2}' overlap ({frac:.0%} of the smaller)")

        # --- leftovers, TBD, notes
        notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
        all_text = "\n".join(slide_text)
        m = LEFTOVER.search(all_text) or LEFTOVER.search(notes)
        if m:
            add("ERROR", n, "leftover", f"leftover placeholder text: '{m.group(0)}'")
        tbd = all_text.count("[TBD]") + notes.count("[TBD]")
        if tbd:
            add("WARN", n, "tbd", f"{tbd} [TBD] marker(s) still to fill")
        if not notes.strip():
            add("WARN" if non_action else "ERROR", n, "notes", "no speaker notes")

        # --- action title
        title_shape = next((s for s in slide.shapes if s.is_placeholder and
                            str(s.placeholder_format.type).split(".")[-1].split(" ")[0] in ("TITLE", "CENTER_TITLE")), None)
        if title_shape is None and not non_action:
            add("ERROR", n, "action-title", "content slide without a title")
        elif title_shape is not None and not non_action:
            t = title_shape.text_frame.text.strip()
            words = len(t.split())
            if words <= 3 or t.endswith(":") or t.isupper():
                add("ERROR", n, "action-title", f"title '{t}' is a label, not a full-sentence message")
            elif words < 6:
                add("WARN", n, "action-title", f"title '{t}' is short for an action title ({words} words)")
            if len(t) > 100:
                add("WARN", n, "action-title", f"title is {len(t)} characters")
            # 34 pt title rule: about 45 characters fit one line; a one-line title area (tall layout
            # variants excluded) with a longer title wraps into the subtitle / body below it
            if (len(t) > TITLE_ONE_LINE_MAX_CHARS and not title_overflow
                    and (title_shape.height or 0) < ONE_LINE_TITLE_MAX_EMU):
                add("WARN", n, "title-length", f"title is {len(t)} characters (> {TITLE_ONE_LINE_MAX_CHARS}): "
                    f"it needs two lines at 34 pt - " + two_line_hint(slide, layout_names))

        # --- source
        has_source = re.search(r"(?im)^\s*sources?\b", all_text) is not None
        if has_chart_or_table and not has_source:
            add("ERROR", n, "source", "chart/table without a 'Source:' line")
        elif has_diagram and not has_source:
            add("WARN", n, "source", "diagram without a 'Source:' line")
    return findings


# --------------------------------------------------------------------------- reporting

def write_report(deck: Path, findings: list[Finding], out_dir: Path, rendered: bool, render_note: str) -> None:
    errs = [f for f in findings if f.level == "ERROR"]
    warns = [f for f in findings if f.level == "WARN"]
    lines = [f"# QA report: {deck.name}", "",
             f"- Errors: {len(errs)}", f"- Warnings: {len(warns)}",
             f"- Render: {render_note}", ""]
    if rendered:
        lines += ["Contact sheet: `contact_sheet.png`; per-slide `slide_NN.png`.", ""]
    for lvl, group in (("ERROR", errs), ("WARN", warns)):
        if group:
            lines += [f"## {lvl}", ""]
            lines += [f"- slide {f.slide or '-'} [{f.check}] {f.message}" for f in group]
            lines.append("")
    if not findings:
        lines.append("No findings.")
    (out_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "report.json").write_text(json.dumps([asdict(f) for f in findings], indent=2), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("deck")
    ap.add_argument("--out-dir")
    ap.add_argument("--no-render", action="store_true", help="skip the PowerPoint COM render")
    ap.add_argument("--fail-on-warn", action="store_true")
    args = ap.parse_args(argv)
    deck = Path(args.deck)
    if not deck.exists():
        print(f"ERROR: deck not found: {deck}", file=sys.stderr)
        return 2
    out_dir = Path(args.out_dir) if args.out_dir else deck.parent / "qa" / deck.stem
    out_dir.mkdir(parents=True, exist_ok=True)

    findings = qa(deck)
    rendered, note = False, "skipped (--no-render)"
    if not args.no_render:
        try:
            pngs = render_pngs(deck, out_dir, dpi=110, prefix="slide")
            contact_sheet(pngs, out_dir / "contact_sheet.png", cols=3, thumb_w=620,
                          labels=[f"slide {i}" for i in range(1, len(pngs) + 1)])
            rendered, note = True, f"{len(pngs)} slides rendered through PowerPoint COM"
        except RenderError as exc:
            findings.append(Finding("ERROR", 0, "render", str(exc)))
            note = f"FAILED: {exc}"
    write_report(deck, findings, out_dir, rendered, note)
    errs = sum(f.level == "ERROR" for f in findings)
    warns = sum(f.level == "WARN" for f in findings)
    for f in findings:
        print(f"{f.level:<5} slide {f.slide or '-':>2} [{f.check}] {f.message}")
    print(f"QA: {errs} error(s), {warns} warning(s); report in {out_dir}")
    return 1 if errs or (args.fail_on_warn and warns) else 0


if __name__ == "__main__":
    sys.exit(main())

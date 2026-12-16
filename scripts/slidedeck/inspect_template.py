#!/usr/bin/env python
"""Inspect a PowerPoint template (.potx/.pptx) and write layout_map.json + a layouts contact sheet.

    python scripts/slidedeck/inspect_template.py "Slidedecks/template/Updated_PowerPoint Corporate_EN2.potx" \
        --out-dir Slidedecks/template/_inspect

Outputs (in --out-dir):
  layout_map.json      every layout (exact name), every placeholder (idx, type, role, geometry in
                       EMU and inches), theme fonts/colours, recommended layout per slide type and
                       the slide types for which the template has no layout
  layouts_contact_sheet.png  one sample slide per layout rendered through PowerPoint COM
                             (skip with --no-render)
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

if __package__ in (None, ""):  # allow `python scripts/slidedeck/inspect_template.py`
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.slidedeck._common import (  # noqa: E402
    EMU_PER_INCH, contact_sheet, default_template, emu_to_in, layout_roles, open_presentation, read_theme,
    render_pngs,
)

SLIDE_TYPES = ["title", "section", "content", "two-column", "chart", "table", "diagram", "closing"]

# Name hints in priority order. They only select among layouts that exist AND pass the
# structural check; a template without these names falls back to pure structure.
NAME_HINTS = {
    "title": [r"^cover_3$", r"^cover_5$", r"^title slide$", r"cover", r"title"],
    "section": [r"^chapter_1$", r"^section header$", r"chapter", r"section", r"divider"],
    "content": [r"^text_1column_1$", r"^title and content$", r"1column", r"content"],
    "two-column": [r"^text_2column_3$", r"^two content$", r"2column", r"two content", r"comparison"],
    "chart": [r"^chart_1column$", r"^text_1column_1$", r"^title and content$", r"content"],
    "table": [r"^table_1column$", r"^text_1column_1$", r"^title and content$", r"content"],
    "diagram": [r"^diagram_full$", r"^text_1column_1$", r"^title and content$", r"content"],
    "closing": [r"^back_cover_1$", r"back_cover", r"closing", r"thank", r"end"],
}


def _summarise(layout, index: int) -> dict:
    roles = layout_roles(layout)
    phs = []
    for r in roles:
        phs.append({
            "idx": r["idx"], "type": r["type"], "role": r["role"], "name": r["name"],
            "prompt_text": r["prompt"],
            "left_emu": r["left"], "top_emu": r["top"], "width_emu": r["width"], "height_emu": r["height"],
            "left_in": emu_to_in(r["left"]), "top_in": emu_to_in(r["top"]),
            "width_in": emu_to_in(r["width"]), "height_in": emu_to_in(r["height"]),
        })
    non_ph = [s for s in layout.shapes if not s.is_placeholder]
    return {
        "index": index, "name": layout.name, "placeholders": phs,
        "non_placeholder_shape_count": len(non_ph),
    }


def _sig(layout_info: dict) -> dict:
    roles = [p["role"] for p in layout_info["placeholders"] if p["role"] != "footer"]
    big = [p for p in layout_info["placeholders"] if p["role"] in ("content", "chart", "table")]
    text_big = [p for p in big if p["role"] == "content"]
    return {
        "has_title": "title" in roles, "has_subtitle": "subtitle" in roles,
        "n_pictures": roles.count("picture"), "n_content": len(big), "n_total": len(roles),
        "n_heading": roles.count("heading"), "big": big, "text_big": text_big,
        "n_chart": roles.count("chart"), "n_table": roles.count("table"),
        "n_source": roles.count("source"),
    }


def _ok(slide_type: str, info: dict) -> bool:
    s = _sig(info)
    if slide_type == "title":
        return s["has_title"] and s["has_subtitle"] and s["n_pictures"] == 0 and s["n_content"] == 0
    if slide_type == "section":
        return s["has_title"] and s["n_pictures"] == 0 and s["n_total"] <= 2
    if slide_type == "content":
        return (s["has_title"] and len(s["text_big"]) == 1 and s["n_chart"] == 0 and s["n_table"] == 0
                and s["n_pictures"] == 0 and s["n_heading"] == 0)
    if slide_type == "two-column":
        if not (s["has_title"] and len(s["text_big"]) == 2 and s["n_chart"] == 0 and s["n_table"] == 0
                and s["n_pictures"] == 0):
            return False
        a, b = s["text_big"]
        return abs((a["top_emu"] or 0) - (b["top_emu"] or 0)) < EMU_PER_INCH * 0.3
    # chart / table / diagram: a native placeholder when the template has one, else the body geometry
    if slide_type == "chart":
        return (s["has_title"] and s["n_chart"] == 1 and s["n_pictures"] == 0 and not s["text_big"]) or _ok("content", info)
    if slide_type == "table":
        return (s["has_title"] and s["n_table"] == 1 and s["n_pictures"] == 0 and not s["text_big"]) or _ok("content", info)
    if slide_type == "diagram":
        return (s["has_title"] and s["n_pictures"] == 1 and not s["text_big"] and s["n_chart"] == 0
                and s["n_table"] == 0) or _ok("content", info)
    if slide_type == "closing":
        return s["n_pictures"] == 0 and s["n_total"] <= 2 and not s["has_subtitle"]
    return False


def recommend(layouts: list[dict]) -> tuple[dict, list[str]]:
    rec: dict[str, dict] = {}
    unmatched: list[str] = []
    for st in SLIDE_TYPES:
        pick = None
        for pat in NAME_HINTS[st]:
            for info in layouts:
                if re.search(pat, info["name"], re.I) and _ok(st, info):
                    pick = (info, f"name hint /{pat}/ + structure check")
                    break
            if pick:
                break
        if pick is None and st in ("content", "chart", "table", "diagram", "two-column"):
            cands = [i for i in layouts if _ok(st, i)]
            if cands:
                best = max(cands, key=lambda i: sum(p["area"] if "area" in p else
                                                    (p["width_in"] or 0) * (p["height_in"] or 0)
                                                    for p in _sig(i)["big"]))
                pick = (best, "structure only (largest content area)")
        if pick is None:
            unmatched.append(st)
            continue
        info, why = pick
        entry = {"layout": info["name"], "reason": why}
        if st in ("chart", "table", "diagram"):
            native = "picture" if st == "diagram" else st
            has_native = any(p["role"] == native for p in info["placeholders"])
            if not has_native:
                entry["note"] = (f"layout has no dedicated {native} placeholder: the {st} is placed at the "
                                 "body placeholder geometry (template-bound, no free positioning)")
        rec[st] = entry
    return rec, unmatched


def build_samples_deck(template: Path, out_pptx: Path) -> list[str]:
    """One sample slide per layout; every text placeholder labelled 'idx N role'."""
    prs = open_presentation(template)
    sldIdLst = prs.slides._sldIdLst
    for sldId in list(sldIdLst):
        prs.part.drop_rel(sldId.rId)
        sldIdLst.remove(sldId)
    names = []
    for layout in prs.slide_layouts:
        slide = prs.slides.add_slide(layout)
        roles = {r["idx"]: r["role"] for r in layout_roles(layout)}
        for ph in slide.placeholders:
            idx = ph.placeholder_format.idx
            if ph.has_text_frame:
                ph.text_frame.text = f"idx {idx} {roles.get(idx, '')}"
        names.append(layout.name)
    prs.save(str(out_pptx))
    return names


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("template", nargs="?", default=None,
                    help="template .potx/.pptx (default: the enriched template if present, else the official one)")
    ap.add_argument("--out-dir", default="Slidedecks/template/_inspect")
    ap.add_argument("--no-render", action="store_true", help="skip the PowerPoint COM contact sheet")
    args = ap.parse_args(argv)

    template = Path(args.template) if args.template else default_template()
    if not template.exists():
        print(f"ERROR: template not found: {template}", file=sys.stderr)
        return 2
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    prs = open_presentation(template)
    layouts = [_summarise(l, i) for i, l in enumerate(prs.slide_layouts)]
    rec, unmatched = recommend(layouts)
    n_loose = sum(1 for l in layouts if l["non_placeholder_shape_count"] and not l["placeholders"])
    layout_map = {
        "template": str(template),
        "slide_width_emu": prs.slide_width, "slide_height_emu": prs.slide_height,
        "slide_width_in": emu_to_in(prs.slide_width), "slide_height_in": emu_to_in(prs.slide_height),
        "master_count": len(prs.slide_masters),
        "sample_slide_count": len(prs.slides),
        "theme": read_theme(prs),
        "layout_count": len(layouts),
        "layouts": layouts,
        "recommended": rec,
        "unmatched_slide_types": unmatched,
        "layouts_without_any_placeholder": [l["name"] for l in layouts if not l["placeholders"]],
        "has_real_placeholders": any(l["placeholders"] for l in layouts),
    }
    (out_dir / "layout_map.json").write_text(json.dumps(layout_map, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"layout_map.json: {len(layouts)} layouts, theme fonts {layout_map['theme']['fonts']}")
    for st in SLIDE_TYPES:
        if st in rec:
            note = f"  ({rec[st]['note']})" if "note" in rec[st] else ""
            print(f"  {st:<11} -> {rec[st]['layout']}{note}")
        else:
            print(f"  {st:<11} -> NO MATCHING LAYOUT")

    if not args.no_render:
        tmp = Path(tempfile.mkdtemp(prefix="slidedeck_inspect_"))
        try:
            sample = tmp / "layout_samples.pptx"
            names = build_samples_deck(template, sample)
            pngs = render_pngs(sample, tmp / "png", dpi=50, prefix="layout")
            labels = [f"{i}: {n}" for i, n in enumerate(names)]
            sheet = contact_sheet(pngs, out_dir / "layouts_contact_sheet.png", cols=6, thumb_w=420, labels=labels)
            print(f"contact sheet: {sheet} ({len(pngs)} layouts rendered)")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

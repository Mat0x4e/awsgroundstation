#!/usr/bin/env python
"""Derive an ENRICHED corporate template from the official one, never editing the official file.

    python scripts/slidedeck/enrich_template.py
    python scripts/slidedeck/enrich_template.py --src "Slidedecks/template/Updated_PowerPoint Corporate_EN2.potx" \
        --out Slidedecks/template/Corporate_EN2_enriched.potx
    python scripts/slidedeck/enrich_template.py --validate Slidedecks/template/Corporate_EN2_enriched.potx

The official template has no chart, table, picture-diagram or source placeholders, and one title
line only. This script ADDS layouts (copied from ``Text_1Column_1``) with real placeholders:

  Chart_1Column      title, subtitle, CHART placeholder (idx 26), source (idx 40)
  Chart_Text         title, subtitle, CHART left (26), text right (25), source (40)
  Table_1Column      title, subtitle, TABLE placeholder (idx 27), source (idx 40)
  Diagram_Full       title, subtitle, large PICTURE placeholder (idx 28), source (idx 40)
  <each of the above and Text_1Column_1> + ``_Title_2Lines``: same, with a title area tall enough
  for two 34 pt lines and everything below shifted down.

Rules: theme fonts/colours only (nothing hard-coded, the 34 pt title is untouched), every
placeholder inside the template's margins/safe area, idx values that do not clash.
Idempotent: the output is always derived from ``--src``; layouts already present in ``--src`` (a
previously enriched file) are skipped. Re-run it whenever the corporate template is refreshed.
The XML is edited with lxml (namespace prefixes are preserved), the package is validated after
writing (layout rels, content types, ``sldLayoutIdLst`` ids unique).
"""
from __future__ import annotations

import argparse
import posixpath
import re
import sys
import zipfile
import zlib
from pathlib import Path

from lxml import etree

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
NS = {"p": NS_P, "a": NS_A, "r": NS_R}
REL_LAYOUT = f"{NS_R}/slideLayout"
REL_MASTER = f"{NS_R}/slideMaster"
CT_LAYOUT = "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"

from scripts.slidedeck._common import ENRICHED_TEMPLATE, OFFICIAL_TEMPLATE, TITLE2_SUFFIX  # noqa: E402

BASE_LAYOUT = "Text_1Column_1"
DEFAULT_SRC = OFFICIAL_TEMPLATE
DEFAULT_OUT = ENRICHED_TEMPLATE

# placeholder idx added by this script (the official layouts use 3, 24, 25, 31-34 ...)
IDX_CHART, IDX_TABLE, IDX_PICTURE, IDX_SOURCE, IDX_TEXT = 26, 27, 28, 40, 25

# geometry (EMU), taken from Text_1Column_1: margins 609600 .. 11582400, body 1628775 .. 6092825
X0, W_FULL = 609601, 10972800
BODY_TOP, BODY_BOTTOM = 1628775, 6092825
SOURCE_H, GAP = 300000, 60000
TITLE_EXTRA = 466000  # one extra 34 pt title line (title box 470898 -> 936898)
SPLIT_W = 6400000     # chart width in Chart_Text
SPLIT_GAP = 300000

KINDS = ["Chart_1Column", "Chart_Text", "Table_1Column", "Diagram_Full"]


def new_layout_names() -> list[str]:
    one = KINDS
    two = [k + TITLE2_SUFFIX for k in [BASE_LAYOUT] + KINDS]
    return one + two


# --------------------------------------------------------------------------- XML helpers

def _parser() -> etree.XMLParser:
    # no entity resolution, no network: the inputs are local package parts
    return etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False, huge_tree=False)


def parse(data: bytes):
    return etree.fromstring(data, _parser())


def dump(root) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _frag(xml: str):
    """Parse a fragment that uses the p:/a:/r: prefixes."""
    wrapper = (f'<w xmlns:p="{NS_P}" xmlns:a="{NS_A}" xmlns:r="{NS_R}">{xml}</w>')
    return parse(wrapper.encode("utf-8"))[0]


def _xfrm(x: int, y: int, cx: int, cy: int) -> str:
    return f'<a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'


def _object_ph(shape_id: int, name: str, ph_attrs: str, geom: tuple, prompt: str) -> str:
    """A chart / table / picture placeholder (type + idx in ``ph_attrs``)."""
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="{name}"/>'
        f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f'<p:nvPr><p:ph {ph_attrs} hasCustomPrompt="1"/></p:nvPr></p:nvSpPr>'
        f'<p:spPr>{_xfrm(*geom)}</p:spPr>'
        f'<p:txBody><a:bodyPr lIns="0"/><a:lstStyle><a:lvl1pPr marL="0" indent="0"><a:buNone/>'
        f'<a:defRPr sz="1600"/></a:lvl1pPr></a:lstStyle>'
        f'<a:p><a:r><a:rPr lang="en-GB" noProof="0"/><a:t>{prompt}</a:t></a:r></a:p></p:txBody></p:sp>'
    )


def _source_ph(shape_id: int, geom: tuple) -> str:
    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="Source Placeholder"/>'
        f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
        f'<p:nvPr><p:ph type="body" sz="quarter" idx="{IDX_SOURCE}" hasCustomPrompt="1"/></p:nvPr></p:nvSpPr>'
        f'<p:spPr>{_xfrm(*geom)}</p:spPr>'
        f'<p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="b"><a:noAutofit/></a:bodyPr>'
        f'<a:lstStyle><a:lvl1pPr marL="0" indent="0"><a:spcBef><a:spcPts val="0"/></a:spcBef>'
        f'<a:spcAft><a:spcPts val="0"/></a:spcAft><a:buNone/><a:defRPr sz="1000" b="0"/></a:lvl1pPr></a:lstStyle>'
        f'<a:p><a:pPr lvl="0"/><a:r><a:rPr lang="en-GB" noProof="0"/><a:t>Source: name of the source, date</a:t></a:r></a:p>'
        f'</p:txBody></p:sp>'
    )


# --------------------------------------------------------------------------- layout generation

def _geometry(kind: str, shift: int) -> dict:
    """Placeholder rectangles for ``kind`` with the body shifted down by ``shift`` EMU."""
    top = BODY_TOP + shift
    obj_h = BODY_BOTTOM - top - SOURCE_H - GAP
    src = (X0, BODY_BOTTOM - SOURCE_H, W_FULL, SOURCE_H)
    g = {"source": src}
    if kind == "Chart_Text":
        g["chart"] = (X0, top, SPLIT_W, obj_h)
        tx = X0 + SPLIT_W + SPLIT_GAP
        g["text"] = (tx, top, X0 + W_FULL - tx, obj_h)
    else:
        g["object"] = (X0, top, W_FULL, obj_h)
    return g


def _renumber_ids(sp_tree) -> None:
    n = 1
    for el in sp_tree.iter("{%s}cNvPr" % NS_P):
        el.set("id", str(n))
        n += 1


def _strip_creation_ids(root) -> None:
    for el in root.iter("{%s}cNvPr" % NS_P):
        for ext in el.findall("a:extLst", NS):
            el.remove(ext)


def build_layout(base_xml: bytes, kind: str, name: str, two_lines: bool) -> bytes:
    """Build one layout part from the base layout (Text_1Column_1)."""
    root = parse(base_xml)
    shift = TITLE_EXTRA if two_lines else 0
    tree = root.find("p:cSld/p:spTree", NS)
    root.find("p:cSld", NS).set("name", name)

    def ph_of(el):
        return el.find("p:nvSpPr/p:nvPr/p:ph", NS)

    title = next(e for e in tree.findall("p:sp", NS) if ph_of(e) is not None and ph_of(e).get("type") == "title")
    subtitle = next(e for e in tree.findall("p:sp", NS) if ph_of(e) is not None and ph_of(e).get("idx") == "24")
    body = next(e for e in tree.findall("p:sp", NS) if ph_of(e) is not None and ph_of(e).get("idx") == str(IDX_TEXT))
    footers = [e for e in tree.findall("p:sp", NS) if ph_of(e) is not None and ph_of(e).get("type") in ("ftr", "sldNum", "dt")]

    if two_lines:
        ext = title.find("p:spPr/a:xfrm/a:ext", NS)
        ext.set("cy", str(int(ext.get("cy")) + TITLE_EXTRA))
        off = subtitle.find("p:spPr/a:xfrm/a:off", NS)
        off.set("y", str(int(off.get("y")) + TITLE_EXTRA))

    geo = _geometry(kind if kind != BASE_LAYOUT else "Text_1Column_1", shift)
    new: list = []
    if kind == BASE_LAYOUT:
        off, ext = body.find("p:spPr/a:xfrm/a:off", NS), body.find("p:spPr/a:xfrm/a:ext", NS)
        off.set("y", str(BODY_TOP + shift))
        ext.set("cy", str(BODY_BOTTOM - BODY_TOP - shift - SOURCE_H - GAP))  # room for the source line
        keep_body = True
    else:
        keep_body = kind == "Chart_Text"
        if keep_body:
            off, ext = body.find("p:spPr/a:xfrm/a:off", NS), body.find("p:spPr/a:xfrm/a:ext", NS)
            x, y, cx, cy = geo["text"]
            off.set("x", str(x)); off.set("y", str(y)); ext.set("cx", str(cx)); ext.set("cy", str(cy))
        if kind == "Chart_1Column":
            new.append(_frag(_object_ph(0, "Chart Placeholder", f'type="chart" sz="quarter" idx="{IDX_CHART}"',
                                        geo["object"], "Click icon to add chart")))
        elif kind == "Chart_Text":
            new.append(_frag(_object_ph(0, "Chart Placeholder", f'type="chart" sz="quarter" idx="{IDX_CHART}"',
                                        geo["chart"], "Click icon to add chart")))
        elif kind == "Table_1Column":
            new.append(_frag(_object_ph(0, "Table Placeholder", f'type="tbl" sz="quarter" idx="{IDX_TABLE}"',
                                        geo["object"], "Click icon to add table")))
        elif kind == "Diagram_Full":
            new.append(_frag(_object_ph(0, "Picture Placeholder", f'type="pic" sz="quarter" idx="{IDX_PICTURE}"',
                                        geo["object"], "Click icon to add diagram or picture")))
        else:  # pragma: no cover
            raise ValueError(kind)
    new.append(_frag(_source_ph(0, geo["source"])))

    # rebuild spTree: group props, title, subtitle, [body], objects, source, footers
    keep = [e for e in tree if e.tag in ("{%s}nvGrpSpPr" % NS_P, "{%s}grpSpPr" % NS_P)]
    ordered = keep + [title, subtitle] + ([body] if keep_body else []) + new + footers
    for e in list(tree):
        tree.remove(e)
    for e in ordered:
        tree.append(e)
    _strip_creation_ids(root)
    _renumber_ids(tree)
    # distinct, deterministic creationId for the new layout
    for v in root.iter("{http://schemas.microsoft.com/office/powerpoint/2010/main}creationId"):
        v.set("val", str(zlib.crc32(name.encode()) & 0x7FFFFFFF))
    return dump(root)


# --------------------------------------------------------------------------- package handling

def _layout_names(zf: zipfile.ZipFile) -> dict[str, str]:
    """layout part name -> layout name."""
    out = {}
    for n in zf.namelist():
        if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", n):
            cs = parse(zf.read(n)).find("p:cSld", NS)
            out[n] = cs.get("name") if cs is not None else ""
    return out


def _rel_target(base_part: str, target: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(base_part), target))


def enrich(src: Path, out: Path) -> dict:
    """Write the enriched template to ``out``; returns {"added": [...], "skipped": [...]}."""
    src, out = Path(src), Path(out)
    if src.resolve() == out.resolve():
        raise ValueError("--out must differ from --src: the official template is never modified")
    with zipfile.ZipFile(src) as zin:
        infos = zin.infolist()
        data = {i.filename: zin.read(i.filename) for i in infos}
        names = _layout_names(zin)
    by_name = {v: k for k, v in names.items()}
    if BASE_LAYOUT not in by_name:
        raise ValueError(f"base layout {BASE_LAYOUT!r} not found in {src}")
    base_xml = data[by_name[BASE_LAYOUT]]
    master_part = "ppt/slideMasters/slideMaster1.xml"
    master_rels_part = "ppt/slideMasters/_rels/slideMaster1.xml.rels"

    master = parse(data[master_part])
    master_rels = parse(data[master_rels_part])
    ct = parse(data["[Content_Types].xml"])
    pres = parse(data["ppt/presentation.xml"])
    lst = master.find("p:sldLayoutIdLst", NS)

    # id space is shared by master ids and layout ids (>= 2147483648)
    ids = [int(e.get("id")) for e in lst] + [int(e.get("id")) for e in pres.iter("{%s}sldMasterId" % NS_P)]
    next_id = max(ids) + 1
    rids = [int(m.group(1)) for e in master_rels if (m := re.fullmatch(r"rId(\d+)", e.get("Id", "")))]
    next_rid = max(rids) + 1
    nums = [int(m.group(1)) for n in names if (m := re.search(r"slideLayout(\d+)\.xml$", n))]
    next_part = max(nums) + 1

    # position of the base layout inside sldLayoutIdLst: new layouts go right after it
    base_rid = next(e.get("Id") for e in master_rels if _rel_target(master_part,
                    e.get("Target")) == by_name[BASE_LAYOUT])
    insert_at = next(i for i, e in enumerate(lst) if e.get("{%s}id" % NS_R) == base_rid) + 1

    added, skipped = [], []
    for name in new_layout_names():
        if name in by_name:
            skipped.append(name)
            continue
        two = name.endswith(TITLE2_SUFFIX)
        kind = name[: -len(TITLE2_SUFFIX)] if two else name
        part = f"ppt/slideLayouts/slideLayout{next_part}.xml"
        data[part] = build_layout(base_xml, kind, name, two)
        data[f"ppt/slideLayouts/_rels/slideLayout{next_part}.xml.rels"] = dump(parse(
            f'<Relationships xmlns="{NS_REL}"><Relationship Id="rId1" Type="{REL_MASTER}" '
            f'Target="../slideMasters/slideMaster1.xml"/></Relationships>'.encode()))
        rid = f"rId{next_rid}"
        rel = etree.SubElement(master_rels, "{%s}Relationship" % NS_REL)
        rel.set("Id", rid); rel.set("Type", REL_LAYOUT); rel.set("Target", f"../slideLayouts/slideLayout{next_part}.xml")
        entry = etree.Element("{%s}sldLayoutId" % NS_P)
        entry.set("id", str(next_id)); entry.set("{%s}id" % NS_R, rid)
        lst.insert(insert_at, entry)
        insert_at += 1
        ov = etree.SubElement(ct, "{%s}Override" % NS_CT)
        ov.set("PartName", "/" + part); ov.set("ContentType", CT_LAYOUT)
        added.append(name)
        next_id += 1; next_rid += 1; next_part += 1

    data[master_part] = dump(master)
    data[master_rels_part] = dump(master_rels)
    data["[Content_Types].xml"] = dump(ct)

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    order = [i.filename for i in infos] + [n for n in data if n not in {i.filename for i in infos}]
    infos_by_name = {i.filename: i for i in infos}
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for n in order:
            zi = zipfile.ZipInfo(n, date_time=infos_by_name[n].date_time if n in infos_by_name else (1980, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = infos_by_name[n].external_attr if n in infos_by_name else 0
            zout.writestr(zi, data[n])
    problems = validate_package(tmp)
    if problems:
        tmp.unlink(missing_ok=True)
        raise ValueError("enriched package failed validation:\n  " + "\n  ".join(problems))
    tmp.replace(out)
    return {"added": added, "skipped": skipped}


# --------------------------------------------------------------------------- validation

def validate_package(path: Path) -> list[str]:
    """Structural validation of the layouts of a .potx/.pptx. Returns a list of problems."""
    problems: list[str] = []
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
        if zf.testzip() is not None:
            problems.append("corrupt zip entry")
        for n in names:
            if n.endswith((".xml", ".rels")):
                try:
                    parse(zf.read(n))
                except etree.XMLSyntaxError as exc:
                    problems.append(f"{n}: not well-formed XML ({exc})")
        ct = parse(zf.read("[Content_Types].xml"))
        overrides = {e.get("PartName"): e.get("ContentType") for e in ct if e.tag == "{%s}Override" % NS_CT}
        layouts = sorted(n for n in names if re.fullmatch(r"ppt/slideLayouts/slideLayout\d+\.xml", n))
        for n in layouts:
            if overrides.get("/" + n) != CT_LAYOUT:
                problems.append(f"{n}: missing/incorrect content type override")
            rels = n.replace("slideLayouts/", "slideLayouts/_rels/") + ".rels"
            if rels not in names:
                problems.append(f"{n}: no rels part")
                continue
            targets = [_rel_target(n, e.get("Target")) for e in parse(zf.read(rels))
                       if e.get("Type") == REL_MASTER]
            if len(targets) != 1 or targets[0] not in names:
                problems.append(f"{n}: layout must have exactly one relationship to an existing slideMaster")
            root = parse(zf.read(n))
            idxs = [e.get("idx") for e in root.iterfind(".//p:ph", NS) if e.get("idx") is not None]
            if len(idxs) != len(set(idxs)):
                problems.append(f"{n}: duplicate placeholder idx {sorted(i for i in idxs if idxs.count(i) > 1)}")
            sp_ids = [e.get("id") for e in root.iter("{%s}cNvPr" % NS_P)]
            if len(sp_ids) != len(set(sp_ids)):
                problems.append(f"{n}: duplicate shape ids")
        for mpart in sorted(n for n in names if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", n)):
            mrels = parse(zf.read(mpart.replace("slideMasters/", "slideMasters/_rels/") + ".rels"))
            rel_by_id = {e.get("Id"): e for e in mrels}
            ids_seen: list[str] = []
            listed_parts = set()
            for e in parse(zf.read(mpart)).iterfind("p:sldLayoutIdLst/p:sldLayoutId", NS):
                ids_seen.append(e.get("id"))
                rel = rel_by_id.get(e.get("{%s}id" % NS_R))
                if rel is None or rel.get("Type") != REL_LAYOUT:
                    problems.append(f"{mpart}: sldLayoutId {e.get('id')} points to a missing layout relationship")
                    continue
                tgt = _rel_target(mpart, rel.get("Target"))
                listed_parts.add(tgt)
                if tgt not in names:
                    problems.append(f"{mpart}: layout part {tgt} does not exist")
            if len(ids_seen) != len(set(ids_seen)):
                problems.append(f"{mpart}: duplicate sldLayoutId ids")
            for rel in mrels:
                if rel.get("Type") == REL_LAYOUT and _rel_target(mpart, rel.get("Target")) not in listed_parts:
                    problems.append(f"{mpart}: layout relationship {rel.get('Id')} is not in sldLayoutIdLst")
        # layout ids must also be unique across masters and presentation.xml sldMasterId
        all_ids: list[str] = []
        for mpart in (n for n in names if re.fullmatch(r"ppt/slideMasters/slideMaster\d+\.xml", n)):
            all_ids += [e.get("id") for e in parse(zf.read(mpart)).iterfind("p:sldLayoutIdLst/p:sldLayoutId", NS)]
        all_ids += [e.get("id") for e in parse(zf.read("ppt/presentation.xml")).iter("{%s}sldMasterId" % NS_P)]
        if len(all_ids) != len(set(all_ids)):
            problems.append("sldMasterId/sldLayoutId ids are not unique across the package")
    return problems


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", default=str(DEFAULT_SRC), help="official template (never modified)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="enriched template to write")
    ap.add_argument("--validate", metavar="POTX", help="only validate the layout structure of a file")
    args = ap.parse_args(argv)
    if args.validate:
        problems = validate_package(Path(args.validate))
        for p in problems:
            print(f"PROBLEM: {p}", file=sys.stderr)
        print("valid" if not problems else f"{len(problems)} problem(s)")
        return 1 if problems else 0
    src, out = Path(args.src), Path(args.out)
    if not src.exists():
        print(f"ERROR: source template not found: {src}", file=sys.stderr)
        return 2
    try:
        res = enrich(src, out)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"wrote {out}: added {len(res['added'])} layout(s) {res['added']}; "
          f"already present {len(res['skipped'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

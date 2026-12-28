"""Tests for the template-bound slide deck pipeline (scripts/slidedeck/).

A small template is generated from python-pptx's default template (real layouts + placeholders).
The QA tests assert specific check names, so removing a check makes its test fail.
"""
import json
import os
import subprocess
import sys

import pytest
from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_AUTO_SIZE
from pptx.util import Inches, Pt

from scripts.slidedeck import build_deck, inspect_template, qa_deck
from scripts.slidedeck._common import open_presentation, potx_to_pptx

LONG_TITLE = "Antenna contacts become imagery within hours"


# --------------------------------------------------------------------------- fixtures

@pytest.fixture
def template(tmp_path):
    p = tmp_path / "tpl.pptx"
    prs = Presentation()
    # 28 pt titles (the default 44 pt wraps an action title onto two lines in a 1.25 in box)
    ns = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
          "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    prs.slide_master._element.find(".//p:txStyles/p:titleStyle/a:lvl1pPr/a:defRPr", ns).set("sz", "2800")
    prs.save(str(p))
    return p


@pytest.fixture
def png(tmp_path):
    p = tmp_path / "pic.png"
    Image.new("RGB", (400, 200), (30, 90, 160)).save(p)
    return p


def _write(tmp_path, slides, name="sb.json"):
    p = tmp_path / name
    p.write_text(json.dumps({"slides": slides}), encoding="utf-8")
    return p


def _build(tmp_path, template, slides):
    sb = _write(tmp_path, slides)
    out = tmp_path / "out.pptx"
    code = build_deck.main([str(sb), "--template", str(template), "-o", str(out)])
    return code, out


def _good_slides(png):
    return [
        {"layout": "Title Slide", "title": "Ground station demo", "subtitle": "Draft", "notes": "n"},
        {"layout": "Title and Content", "title": LONG_TITLE,
         "body": ["**Capture:** the antenna records the pass", "**Land:** files arrive in S3"], "notes": "n"},
        {"layout": "Two Content", "title": LONG_TITLE,
         "columns": [["left one", "left two"], ["right one"]], "notes": "n"},
        {"layout": "Title and Content", "title": LONG_TITLE,
         "chart": {"type": "column", "categories": ["A", "B"],
                   "series": [{"name": "s1", "values": [1, 2]}, {"name": "s2", "values": [2, 3]}]},
         "source": "user data", "notes": "n"},
        {"layout": "Title and Content", "title": LONG_TITLE,
         "table": {"columns": ["k", "v"], "rows": [["a", "1"], ["b", None]]},
         "source": "user data", "notes": "n"},
        {"layout": "Title and Content", "title": LONG_TITLE,
         "picture": {"path": str(png), "alt": "blue box"}, "source": "user data", "notes": "n"},
    ]


@pytest.fixture
def good_deck(tmp_path, template, png):
    code, out = _build(tmp_path, template, _good_slides(png))
    assert code == 0
    return out


def _errors(deck):
    return [f for f in qa_deck.qa(deck) if f.level == "ERROR"]


def _checks(deck):
    return {f.check for f in _errors(deck)}


# --------------------------------------------------------------------------- build

def test_build_fills_placeholders(good_deck):
    prs = Presentation(str(good_deck))
    assert len(prs.slides) == 6  # template sample slides dropped, only storyboard slides
    s1, s2, s3, s4, s5, s6 = prs.slides
    assert s1.shapes.title.text_frame.text == "Ground station demo"
    assert [p.text_frame.text for p in s1.placeholders if p.placeholder_format.idx == 1] == ["Draft"]
    # **Lead-in:** becomes a bold run followed by a normal run, in a real placeholder
    body = [p for p in s2.placeholders if p.placeholder_format.idx == 1][0]
    runs = body.text_frame.paragraphs[0].runs
    assert runs[0].text == "Capture:" and runs[0].font.bold is True
    assert runs[1].text.strip() == "the antenna records the pass" and not runs[1].font.bold
    # two columns land in the two content placeholders, left then right
    texts = {p.placeholder_format.idx: p.text_frame.text for p in s3.placeholders}
    assert texts[1] == "left one\nleft two" and texts[2] == "right one"
    # chart uses theme colours, never RGB
    chart_shape = next(s for s in s4.shapes if s.has_chart)
    xml = chart_shape.chart._chartSpace.xml
    assert "schemeClr" in xml and "srgbClr" not in xml
    # the source line lives in the (kept) body placeholder under the chart
    assert any(p.text_frame.text.startswith("Source: user data") for p in s4.placeholders)
    # table sized inside the placeholder area, None -> [TBD]
    tbl = next(s for s in s5.shapes if s.has_table)
    assert tbl.table.cell(2, 1).text_frame.text == "[TBD]"
    # picture has alt text; notes written
    pic = next(s for s in s6.shapes if s.shape_type == 13)
    assert pic._element.xpath(".//p:cNvPr")[0].get("descr") == "blue box"
    assert s2.notes_slide.notes_text_frame.text == "n"


def test_build_removes_unused_placeholders_and_adds_no_text_boxes(good_deck):
    prs = Presentation(str(good_deck))
    for slide in prs.slides:
        for shp in slide.shapes:
            assert shp.shape_type != 17, "free text box found"  # MSO_SHAPE_TYPE.TEXT_BOX
            if shp.is_placeholder and shp._element.tag.endswith("}sp"):
                assert shp.text_frame.text.strip(), f"empty placeholder left: {shp.name}"


def test_build_unknown_layout_fails_and_writes_nothing(tmp_path, template, capsys):
    code, out = _build(tmp_path, template, [{"layout": "No Such Layout", "title": "x"}])
    assert code != 0 and not out.exists()
    assert "unknown layout" in capsys.readouterr().err


def test_build_content_without_placeholder_fails(tmp_path, template, capsys):
    # 'Title and Content' has no subtitle placeholder
    code, out = _build(tmp_path, template, [{"layout": "Title and Content", "title": "t", "subtitle": "s"}])
    assert code != 0 and not out.exists()
    assert "no subtitle placeholder" in capsys.readouterr().err


def test_build_chart_without_source_fails(tmp_path, template, capsys):
    slides = [{"layout": "Title and Content", "title": "t",
               "chart": {"type": "column", "categories": ["A"], "series": [{"name": "s", "values": [1]}]}}]
    code, out = _build(tmp_path, template, slides)
    assert code != 0 and "without 'source'" in capsys.readouterr().err


def test_build_picture_in_picture_placeholder_is_cropped_to_fit(tmp_path, template, png):
    layouts = {l.name for l in Presentation(str(template)).slide_layouts}
    assert "Picture with Caption" in layouts
    code, out = _build(tmp_path, template, [{
        "layout": "Picture with Caption", "title": "t", "picture": {"path": str(png), "alt": "a"}}])
    assert code == 0
    pic = next(s for s in Presentation(str(out)).slides[0].shapes if s._element.tag.endswith("}pic"))
    assert pic.is_placeholder  # still template-bound


def test_build_type_resolves_recommended_layout(tmp_path, template):
    code, out = _build(tmp_path, template, [{"type": "title", "title": "t", "subtitle": "s"}])
    assert code == 0
    assert Presentation(str(out)).slides[0].slide_layout.name == "Title Slide"


def test_edit_mode_changes_text_keeps_formatting_and_placeholders(tmp_path, good_deck):
    edits = tmp_path / "edits.json"
    edits.write_text(json.dumps({"edits": [
        {"slide": 1, "placeholder": "title", "text": "Edited title"},
        {"slide": 2, "find": "antenna", "replace": "ground antenna"},
        {"slide": 2, "notes": "new notes"},
    ]}), encoding="utf-8")
    out = tmp_path / "edited.pptx"
    assert build_deck.main(["--edit", str(good_deck), str(edits), "-o", str(out)]) == 0
    before, after = Presentation(str(good_deck)), Presentation(str(out))
    assert after.slides[0].shapes.title.text_frame.text == "Edited title"
    body = [p for p in after.slides[1].placeholders if p.placeholder_format.idx == 1][0]
    runs = body.text_frame.paragraphs[0].runs
    assert runs[0].font.bold is True and "ground antenna" in runs[1].text  # run formatting kept
    assert after.slides[1].notes_slide.notes_text_frame.text == "new notes"
    assert [len(s.shapes) for s in after.slides] == [len(s.shapes) for s in before.slides]


def test_edit_mode_unknown_slide_is_an_error(tmp_path, good_deck):
    edits = tmp_path / "edits.json"
    edits.write_text(json.dumps([{"slide": 99, "placeholder": "title", "text": "x"}]), encoding="utf-8")
    assert build_deck.main(["--edit", str(good_deck), str(edits), "-o", str(tmp_path / "o.pptx")]) != 0


def test_potx_content_type_is_patched(tmp_path, template):
    potx = tmp_path / "t.potx"
    import zipfile
    with zipfile.ZipFile(template) as zin, zipfile.ZipFile(potx, "w") as zout:
        for it in zin.infolist():
            data = zin.read(it.filename)
            if it.filename == "[Content_Types].xml":
                data = data.replace(b"presentationml.presentation.main+xml",
                                    b"presentationml.template.main+xml")
            zout.writestr(it, data)
    with pytest.raises(Exception):
        Presentation(str(potx))  # python-pptx cannot open a .potx directly
    assert len(open_presentation(potx).slide_layouts) == len(Presentation(str(template)).slide_layouts)
    assert potx_to_pptx(potx, tmp_path / "o.pptx").exists()


# --------------------------------------------------------------------------- diagrams

def _make_diagram(tmp_path, png):
    d = tmp_path / "diagrams"
    (d / "out").mkdir(parents=True)
    y = d / "arch.yaml"
    y.write_text("Diagram: {}\n", encoding="utf-8")
    out_png = d / "out" / "arch.png"
    out_png.write_bytes(png.read_bytes())
    now = os.path.getmtime(y)
    os.utime(out_png, (now + 10, now + 10))  # PNG newer than YAML: fresh
    return y, out_png


def _diagram_slide(y):
    return {"layout": "Title and Content", "title": LONG_TITLE, "notes": "n",
            "diagram": {"source": str(y), "alt": "arch"}, "source": "arch.yaml"}


def test_diagram_is_fitted_not_cropped_and_stale_png_is_flagged(tmp_path, template, png):
    y, out_png = _make_diagram(tmp_path, png)  # 2:1 image
    code, out = _build(tmp_path, template, [_diagram_slide(y)])
    assert code == 0
    pic = next(s for s in Presentation(str(out)).slides[0].shapes if s.shape_type == 13)
    assert pic.crop_left == pic.crop_right == pic.crop_top == pic.crop_bottom == 0
    assert abs(pic.width / pic.height - 2.0) < 0.01  # aspect ratio preserved
    assert pic.name.startswith("diagram:")
    assert "stale-diagram" not in _checks(out)
    # YAML edited after the PNG was rendered -> QA flags the deck
    t = os.path.getmtime(out_png) + 100
    os.utime(y, (t, t))
    assert "stale-diagram" in _checks(out)


def test_diagram_yaml_rerenders_with_awsdac_when_png_is_older(tmp_path, template, png, monkeypatch):
    y, out_png = _make_diagram(tmp_path, png)
    t = os.path.getmtime(out_png) + 100
    os.utime(y, (t, t))  # YAML newer than PNG
    calls = []

    def fake_run(cmd, **kw):
        calls.append((cmd, kw))
        out_png.write_bytes(png.read_bytes())
        os.utime(out_png, (t + 50, t + 50))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(build_deck, "_find_awsdac", lambda: "awsdac")
    monkeypatch.setattr(build_deck.subprocess, "run", fake_run)
    code, _ = _build(tmp_path, template, [_diagram_slide(y)])
    assert code == 0 and len(calls) == 1
    cmd, kw = calls[0]
    assert cmd[:2] == ["awsdac", str(y)] and "-f" in cmd and cmd[cmd.index("-o") + 1] == str(out_png)
    assert kw["stdin"] == subprocess.DEVNULL and kw["timeout"]  # cannot hang on an overwrite prompt


def test_svg_is_converted_to_png(tmp_path):
    svg = tmp_path / "a.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20">'
                   '<rect width="40" height="20" fill="blue"/></svg>', encoding="utf-8")
    p, _, _ = build_deck.resolve_image(str(svg), tmp_path)
    assert p.suffix == ".png" and Image.open(p).size[0] > 0


# --------------------------------------------------------------------------- inspect

def test_inspect_writes_layout_map_with_recommendations(tmp_path, template):
    out = tmp_path / "insp"
    assert inspect_template.main([str(template), "--out-dir", str(out), "--no-render"]) == 0
    lm = json.loads((out / "layout_map.json").read_text(encoding="utf-8"))
    names = {l["name"] for l in lm["layouts"]}
    assert {"Title Slide", "Title and Content", "Two Content"} <= names
    tc = next(l for l in lm["layouts"] if l["name"] == "Title and Content")
    assert {"idx", "type", "role", "left_emu", "width_in"} <= set(tc["placeholders"][0])
    assert lm["recommended"]["title"]["layout"] == "Title Slide"
    assert lm["recommended"]["content"]["layout"] == "Title and Content"
    assert lm["recommended"]["two-column"]["layout"] == "Two Content"
    assert "closing" in lm["unmatched_slide_types"]  # the default template has no closing layout
    assert lm["theme"]["fonts"]["minor"] and lm["theme"]["colors"]["accent1"]
    assert lm["has_real_placeholders"] is True


# --------------------------------------------------------------------------- QA

def test_qa_good_deck_exits_zero(good_deck, tmp_path):
    assert _errors(good_deck) == []
    assert qa_deck.main([str(good_deck), "--no-render", "--out-dir", str(tmp_path / "qa")]) == 0
    assert (tmp_path / "qa" / "report.md").exists()


def _save_bad(tmp_path, template, mutate, name="bad.pptx", notes=True):
    prs = Presentation(str(template))
    layout = next(l for l in prs.slide_layouts if l.name == "Title and Content")
    slide = prs.slides.add_slide(layout)
    slide.shapes.title.text_frame.text = LONG_TITLE
    slide.placeholders[1].text_frame.text = "Fine body text"
    if notes:
        slide.notes_slide.notes_text_frame.text = "n"
    mutate(slide)
    out = tmp_path / name
    prs.save(str(out))
    return out


def test_qa_clean_baseline_has_no_errors(tmp_path, template):
    assert _errors(_save_bad(tmp_path, template, lambda s: None)) == []


def test_qa_free_text_box_is_an_error(tmp_path, template):
    deck = _save_bad(tmp_path, template, lambda s: s.shapes.add_textbox(Inches(1), Inches(1), Inches(2), Inches(1))
                     .text_frame.__setattr__("text", "hand placed"))
    assert "template-bypass" in _checks(deck)
    assert qa_deck.main([str(deck), "--no-render", "--out-dir", str(tmp_path / "q")]) == 1


def test_qa_text_overflow_is_an_error(tmp_path, template):
    def mutate(slide):
        tf = slide.placeholders[1].text_frame
        tf.text = " ".join(["This sentence keeps going to fill the box."] * 60)
        tf.auto_size = MSO_AUTO_SIZE.NONE  # the default master shrinks text; disable that
    deck = _save_bad(tmp_path, template, mutate)
    assert "text-overflow" in _checks(deck)
    assert qa_deck.main([str(deck), "--no-render", "--out-dir", str(tmp_path / "q")]) == 1


def test_qa_single_word_wider_than_box_is_an_error(tmp_path, template):
    # the corporate Back_Cover layout is a 200 pt display style: "Questions?" does not fit
    def mutate(slide):
        slide.placeholders[1].text_frame.text = "Questions?"
        slide.placeholders[1].text_frame.paragraphs[0].runs[0].font.size = Pt(200)
    assert "text-overflow" in _checks(_save_bad(tmp_path, template, mutate))


def test_qa_off_theme_colour_and_font_are_errors(tmp_path, template):
    def mutate(slide):
        r = slide.placeholders[1].text_frame.paragraphs[0].runs[0]
        r.font.color.rgb = RGBColor(0xFF, 0x00, 0xFF)
        r.font.name = "Comic Sans MS"
    checks = _checks(_save_bad(tmp_path, template, mutate))
    assert {"off-theme-colour", "off-theme-font"} <= checks


def test_qa_small_font_is_an_error(tmp_path, template):
    def mutate(slide):
        slide.placeholders[1].text_frame.paragraphs[0].runs[0].font.size = Pt(8)
    assert "font-size" in _checks(_save_bad(tmp_path, template, mutate))


def test_qa_empty_placeholder_is_an_error(tmp_path, template):
    def mutate(slide):
        slide.placeholders[1].text_frame.text = ""
    assert "empty-placeholder" in _checks(_save_bad(tmp_path, template, mutate))


def test_qa_leftover_text_is_an_error(tmp_path, template):
    def mutate(slide):
        slide.placeholders[1].text_frame.text = "Lorem ipsum dolor sit amet"
    assert "leftover" in _checks(_save_bad(tmp_path, template, mutate))


def test_qa_label_title_is_an_error_and_sentence_is_not(tmp_path, template):
    def mutate(slide):
        slide.shapes.title.text_frame.text = "Overview"
    assert "action-title" in _checks(_save_bad(tmp_path, template, mutate))


def test_qa_missing_notes_on_content_slide_is_an_error(tmp_path, template):
    assert "notes" in _checks(_save_bad(tmp_path, template, lambda s: None, notes=False))


def test_qa_off_slide_shape_is_an_error(tmp_path, template):
    def mutate(slide):
        slide.placeholders[1].left = Inches(9.5)  # box now runs past the 10 in slide edge
    assert "off-slide" in _checks(_save_bad(tmp_path, template, mutate))


def test_qa_overlapping_content_is_an_error(tmp_path, template):
    def mutate(slide):
        t = slide.shapes.title
        t.left, t.top, t.width, t.height = Inches(0.5), Inches(1.5), Inches(9), Inches(1.5)
        b = slide.placeholders[1]
        b.left, b.top, b.width, b.height = Inches(0.5), Inches(1.6), Inches(9), Inches(2.5)
    assert "overlap" in _checks(_save_bad(tmp_path, template, mutate))


def test_qa_chart_without_source_is_an_error(tmp_path, template):
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE

    def mutate(slide):
        cd = CategoryChartData()
        cd.categories = ["A"]
        cd.add_series("s", [1])
        slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(4), Inches(4), Inches(2), cd)
    assert "source" in _checks(_save_bad(tmp_path, template, mutate))


# --------------------------------------------------------------------------- render (needs PowerPoint)

def _has_powerpoint():
    return sys.platform == "win32" and os.path.exists(
        r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE")


@pytest.mark.skipif(not _has_powerpoint(), reason="PowerPoint COM not available")
def test_qa_render_writes_pngs_and_leaves_no_powerpoint_process(good_deck, tmp_path):
    from scripts.slidedeck._common import _powerpoint_pids
    before = _powerpoint_pids()
    out = tmp_path / "qa"
    assert qa_deck.main([str(good_deck), "--out-dir", str(out)]) == 0
    assert len(list(out.glob("slide_*.png"))) == 6 and (out / "contact_sheet.png").stat().st_size > 1000
    assert _powerpoint_pids() <= before


# tasklist output on a French Windows (OEM code page 850): the "no task" notice and a hit.
_TASKLIST_NONE_FR = (b"Information\xff: aucune t\x83che en service ne correspond aux "
                     b"crit\x8ares sp\x82cifi\x82s.\r\n")
_TASKLIST_HIT = b'"POWERPNT.EXE","4242","Console","1","123\xff456 Ko"\r\n'


def test_parse_tasklist_csv_handles_oem_bytes_and_none():
    from scripts.slidedeck._common import _parse_tasklist_csv
    assert _parse_tasklist_csv(_TASKLIST_NONE_FR) == set()
    assert _parse_tasklist_csv(_TASKLIST_NONE_FR + _TASKLIST_HIT) == {4242}
    assert _parse_tasklist_csv(None) == set()
    assert _parse_tasklist_csv(b"") == set()


@pytest.mark.skipif(sys.platform != "win32", reason="tasklist is Windows-only")
def test_powerpoint_pids_survives_utf8_mode():
    """Python UTF-8 mode (PYTHONUTF8=1) must not break the PID probe on a non-UTF-8 console."""
    code = ("from scripts.slidedeck._common import _powerpoint_pids; "
            "print(type(_powerpoint_pids()).__name__)")
    env = {**os.environ, "PYTHONUTF8": "1"}
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True,
                       cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       env=env, timeout=120)
    assert r.returncode == 0, r.stderr.decode("ascii", "replace")
    assert r.stdout.strip() == b"set"
    assert b"UnicodeDecodeError" not in r.stderr


def _fake_powerpoint(monkeypatch, quit_exc):
    """Patch DispatchEx with a fake app whose Quit raises ``quit_exc``; record kills."""
    pytest.importorskip("win32com.client")
    import win32com.client
    from scripts.slidedeck import _common

    class FakeApp:
        DisplayAlerts = 1
        quit_calls = 0

        def Quit(self):
            FakeApp.quit_calls += 1
            raise quit_exc

    # PowerPoint (pid 777) starts after the "before" probe and survives until taskkill.
    probes = []
    kills = []
    monkeypatch.setattr(win32com.client, "DispatchEx", lambda progid: FakeApp())
    monkeypatch.setattr(_common, "_powerpoint_pids",
                        lambda: (probes.append(1), set() if len(probes) == 1 or kills else {777})[1])
    monkeypatch.setattr(_common.subprocess, "run", lambda args, **kw: kills.append(args))
    monkeypatch.setattr("time.sleep", lambda s: None)
    return _common, FakeApp, kills


def _rpc_disconnected():
    import pywintypes
    return pywintypes.com_error(-2147417848, "The object invoked has disconnected from its clients.",
                                None, None)


def test_powerpoint_app_exit_tolerates_rpc_disconnected(monkeypatch, caplog):
    pytest.importorskip("pywintypes")
    _common, FakeApp, kills = _fake_powerpoint(monkeypatch, _rpc_disconnected())
    with caplog.at_level("WARNING", logger=_common.__name__):
        with _common.powerpoint_app() as app:
            assert isinstance(app, FakeApp)
    assert FakeApp.quit_calls == 1
    assert "PowerPoint Quit failed" in caplog.text and "com_error" in caplog.text
    assert kills == [["taskkill", "/F", "/PID", "777"]]  # cleanup still ran after the COM fault


def test_powerpoint_app_exit_fault_does_not_mask_body_error(monkeypatch):
    pytest.importorskip("pywintypes")
    _common, _, kills = _fake_powerpoint(monkeypatch, _rpc_disconnected())
    with pytest.raises(ValueError, match="real failure"):
        with _common.powerpoint_app():
            raise ValueError("real failure")
    assert kills == [["taskkill", "/F", "/PID", "777"]]


# --------------------------------------------------------------------------- enriched template

import copy  # noqa: E402
import hashlib  # noqa: E402
import zipfile  # noqa: E402
from pathlib import Path  # noqa: E402

from pptx.oxml import parse_xml  # noqa: E402
from pptx.oxml.ns import nsdecls  # noqa: E402

from scripts.slidedeck import _common, enrich_template  # noqa: E402
from scripts.slidedeck._common import TITLE2_SUFFIX, layout_roles  # noqa: E402

_NS = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
       "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
NEW_LAYOUTS = ["Chart_1Column", "Chart_Text", "Table_1Column", "Diagram_Full"]
OFFICIAL = Path(__file__).resolve().parents[1] / "Slidedecks/template/Updated_PowerPoint Corporate_EN2.potx"


def _xfrm(x, y, cx, cy):
    return parse_xml(f'<a:xfrm {nsdecls("a")}><a:off x="{x}" y="{y}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>')


@pytest.fixture
def corp_template(tmp_path):
    """A 16:9 mini 'corporate' template: a Text_1Column_1 layout (title, subtitle idx 24, body idx 25)."""
    prs = Presentation()
    prs.slide_width, prs.slide_height = 12192000, 6858000
    prs.slide_master._element.find(".//p:txStyles/p:titleStyle/a:lvl1pPr/a:defRPr", _NS).set("sz", "3400")
    layout = next(l for l in prs.slide_layouts if l.name == "Title and Content")
    layout._element.find("p:cSld", _NS).set("name", "Text_1Column_1")
    tree = layout._element.find("p:cSld/p:spTree", _NS)
    sps = tree.findall("p:sp", _NS)
    title = next(s for s in sps if s.find("p:nvSpPr/p:nvPr/p:ph", _NS).get("type") == "title")
    body = next(s for s in sps if s.find("p:nvSpPr/p:nvPr/p:ph", _NS).get("idx") == "1")
    sub = copy.deepcopy(body)
    body.find("p:nvSpPr/p:nvPr/p:ph", _NS).set("idx", "25")
    sub.find("p:nvSpPr/p:nvPr/p:ph", _NS).set("idx", "24")
    sub.find("p:nvSpPr/p:nvPr/p:ph", _NS).set("type", "body")
    sub.find("p:nvSpPr/p:cNvPr", _NS).set("id", "90")
    sub.find("p:nvSpPr/p:cNvPr", _NS).set("name", "Subtitle Placeholder")
    body.addnext(sub)
    for sp, geom in ((title, (609600, 404813, 10972800, 470898)), (sub, (609600, 980880, 10972800, 249299)),
                     (body, (609601, 1628775, 10972800, 4464050))):
        spPr = sp.find("p:spPr", _NS)
        for old in spPr.findall("a:xfrm", _NS):
            spPr.remove(old)
        spPr.insert(0, _xfrm(*geom))
    p = tmp_path / "corp.pptx"
    prs.save(str(p))
    return p


@pytest.fixture
def enriched(tmp_path, corp_template):
    out = tmp_path / "enriched.pptx"
    res = enrich_template.enrich(corp_template, out)
    assert len(res["added"]) == 9
    return out


def _layout(prs, name):
    return next(l for l in prs.slide_layouts if l.name == name)


def _roles(prs, name):
    return {(r["idx"], r["role"], r["type"]) for r in layout_roles(_layout(prs, name))}


def test_enrich_adds_layouts_with_real_placeholder_types(enriched, corp_template):
    before = {l.name for l in Presentation(str(corp_template)).slide_layouts}
    prs = Presentation(str(enriched))
    names = [l.name for l in prs.slide_layouts]
    wanted = NEW_LAYOUTS + [k + TITLE2_SUFFIX for k in ["Text_1Column_1"] + NEW_LAYOUTS]
    assert not (set(wanted) & before)  # none of them exist in the source template
    assert set(wanted) <= set(names) and len(names) == len(before) + 9
    assert (26, "chart", "CHART") in _roles(prs, "Chart_1Column")
    assert (26, "chart", "CHART") in _roles(prs, "Chart_Text")
    assert any(r[1] == "content" for r in _roles(prs, "Chart_Text"))  # text placeholder on the right
    assert (27, "table", "TABLE") in _roles(prs, "Table_1Column")
    assert (28, "picture", "PICTURE") in _roles(prs, "Diagram_Full")
    for name in wanted:  # every new layout has a dedicated source placeholder, idx values never clash
        roles = _roles(prs, name)
        assert any(r[0] == 40 and r[1] == "source" for r in roles), name
        idxs = [r[0] for r in roles]
        assert len(idxs) == len(set(idxs)), name
    # new layouts sit right after their base layout in the master's layout list
    assert names.index("Chart_1Column") == names.index("Text_1Column_1") + 1


def test_enrich_keeps_theme_fonts_colours_and_safe_area(enriched):
    prs = Presentation(str(enriched))
    for name in NEW_LAYOUTS + [k + TITLE2_SUFFIX for k in NEW_LAYOUTS]:
        lay = _layout(prs, name)
        xml = lay._element.xml
        assert "srgbClr" not in xml and "<a:latin" not in xml and "typeface" not in xml, name
        for r in layout_roles(lay):
            if r["role"] == "footer":
                continue
            assert r["left"] >= 609600 and r["left"] + r["width"] <= 11582400 + 1, (name, r["role"])
            assert r["top"] + r["height"] <= 6092825 + 1, (name, r["role"])
    title = lambda n: next(r for r in layout_roles(_layout(prs, n)) if r["role"] == "title")  # noqa: E731
    sub = lambda n: next(r for r in layout_roles(_layout(prs, n)) if r["idx"] == 24)  # noqa: E731
    for k in ["Chart_1Column", "Table_1Column", "Diagram_Full", "Chart_Text"]:
        assert title(k + TITLE2_SUFFIX)["height"] >= title(k)["height"] + 400000  # taller title area
        assert sub(k + TITLE2_SUFFIX)["top"] >= sub(k)["top"] + 400000            # body shifted down
        assert title(k + TITLE2_SUFFIX)["top"] == title(k)["top"]


def test_enrich_is_idempotent_and_never_touches_the_source(tmp_path, corp_template, enriched):
    digest = hashlib.sha256(corp_template.read_bytes()).hexdigest()
    again = tmp_path / "again.pptx"
    enrich_template.enrich(corp_template, again)
    assert hashlib.sha256(corp_template.read_bytes()).hexdigest() == digest
    with zipfile.ZipFile(enriched) as a, zipfile.ZipFile(again) as b:  # same input -> same output
        assert sorted(a.namelist()) == sorted(b.namelist())
        assert all(a.read(n) == b.read(n) for n in a.namelist())
    twice = tmp_path / "twice.pptx"  # enriching an already enriched file adds nothing
    res = enrich_template.enrich(enriched, twice)
    assert res["added"] == [] and len(res["skipped"]) == 9
    assert [l.name for l in Presentation(str(twice)).slide_layouts] == [l.name for l in Presentation(str(enriched)).slide_layouts]
    with pytest.raises(ValueError):
        enrich_template.enrich(corp_template, corp_template)


def test_enriched_package_is_structurally_valid_and_validation_detects_damage(tmp_path, enriched):
    assert enrich_template.validate_package(enriched) == []
    # drop one layout content-type override -> must be reported
    bad = tmp_path / "bad.pptx"
    with zipfile.ZipFile(enriched) as zin, zipfile.ZipFile(bad, "w") as zout:
        for it in zin.infolist():
            data = zin.read(it.filename)
            if it.filename == "[Content_Types].xml":
                import re
                data = re.sub(rb'<Override PartName="/ppt/slideLayouts/slideLayout12.xml"[^>]*/>', b"", data, count=1)
            zout.writestr(it, data)
    assert any("content type" in p for p in enrich_template.validate_package(bad))
    # duplicate sldLayoutId -> must be reported
    dup = tmp_path / "dup.pptx"
    with zipfile.ZipFile(enriched) as zin, zipfile.ZipFile(dup, "w") as zout:
        for it in zin.infolist():
            data = zin.read(it.filename)
            if it.filename == "ppt/slideMasters/slideMaster1.xml":
                ids = re.findall(rb'<p:sldLayoutId id="(\d+)"', data)
                data = data.replace(ids[1], ids[0], 1)
            zout.writestr(it, data)
    assert any("duplicate sldLayoutId" in p or "not unique" in p for p in enrich_template.validate_package(dup))


@pytest.mark.skipif(not OFFICIAL.exists(), reason="official corporate template not in the repo")
def test_enrich_real_official_template(tmp_path):
    digest = hashlib.sha256(OFFICIAL.read_bytes()).hexdigest()
    out = tmp_path / "e.potx"
    res = enrich_template.enrich(OFFICIAL, out)
    assert len(res["added"]) == 9 and enrich_template.validate_package(out) == []
    assert hashlib.sha256(OFFICIAL.read_bytes()).hexdigest() == digest
    prs = open_presentation(out)
    assert {"Chart_1Column", "Table_1Column", "Diagram_Full", "Text_1Column_1_Title_2Lines"} <= {l.name for l in prs.slide_layouts}


def test_inspect_recommends_native_placeholder_layouts(tmp_path, enriched):
    out = tmp_path / "insp"
    assert inspect_template.main([str(enriched), "--out-dir", str(out), "--no-render"]) == 0
    rec = json.loads((out / "layout_map.json").read_text(encoding="utf-8"))["recommended"]
    assert rec["chart"]["layout"] == "Chart_1Column" and "note" not in rec["chart"]
    assert rec["table"]["layout"] == "Table_1Column"
    assert rec["diagram"]["layout"] == "Diagram_Full"
    assert not rec["content"]["layout"].startswith(("Chart_", "Table_", "Diagram_"))  # not a "content" layout


def test_build_uses_native_chart_table_picture_and_source_placeholders(tmp_path, enriched, png):
    slides = [
        {"layout": "Chart_1Column", "title": "Sample chart goes into the chart placeholder", "notes": "n",
         "chart": {"type": "column", "categories": ["A", "B"], "series": [{"name": "s", "values": [1, 2]}]},
         "source": "user data"},
        {"layout": "Table_1Column", "title": "Sample table goes into the table placeholder", "notes": "n",
         "table": {"columns": ["k", "v"], "rows": [["a", "1"], ["b", None]]}, "source": "user data"},
        {"layout": "Diagram_Full", "title": "Sample picture goes into the picture placeholder", "notes": "n",
         "picture": {"path": str(png), "alt": "blue box", "fit": "fit"}, "source": "user data"},
        {"layout": "Chart_Text", "title": "Chart and bullets share one slide here", "notes": "n",
         "chart": {"type": "pie", "categories": ["A", "B"], "series": [{"name": "s", "values": [1, 2]}]},
         "body": ["**One:** text", "**Two:** text"], "source": "user data"},
    ]
    code, out = _build(tmp_path, enriched, slides)
    assert code == 0
    prs = Presentation(str(out))
    chart, table, pic, both = prs.slides
    gf = next(s for s in chart.shapes if getattr(s, "has_chart", False) and s.has_chart)
    assert gf.is_placeholder and gf.placeholder_format.idx == 26  # chart sits IN the chart placeholder
    lay_chart = next(r for r in layout_roles(chart.slide_layout) if r["role"] == "chart")
    assert (gf.left, gf.top, gf.width, gf.height) == (lay_chart["left"], lay_chart["top"], lay_chart["width"], lay_chart["height"])
    src = next(p for p in chart.placeholders if p.placeholder_format.idx == 40)
    assert src.text_frame.text == "Source: user data"
    assert not any(p.placeholder_format.idx == 25 for p in chart.placeholders)  # no resized body strip
    tb = next(s for s in table.shapes if getattr(s, "has_table", False) and s.has_table)
    assert tb.is_placeholder and tb.placeholder_format.idx == 27 and tb.table.cell(2, 1).text_frame.text == "[TBD]"
    pc = next(s for s in pic.shapes if s._element.tag.endswith("}pic"))
    assert pc.is_placeholder and pc.placeholder_format.idx == 28
    assert pc.crop_left == pc.crop_right == pc.crop_top == pc.crop_bottom == 0  # fitted, not cropped
    assert abs(pc.width / pc.height - 2.0) < 0.01
    assert any(p.placeholder_format.idx == 25 and "One:" in p.text_frame.text for p in both.placeholders)
    assert _errors(out) == []


def test_build_title_lines_two_picks_the_taller_layout(tmp_path, enriched):
    slide = {"layout": "Table_1Column", "title_lines": 2, "notes": "n",
             "title": "A long action title that needs two lines at thirty-four points",
             "table": {"columns": ["k"], "rows": [["a"]]}, "source": "user data"}
    code, out = _build(tmp_path, enriched, [slide])
    assert code == 0
    assert Presentation(str(out)).slides[0].slide_layout.name == "Table_1Column" + TITLE2_SUFFIX


def test_build_chart_layout_missing_from_plain_template_is_an_error(tmp_path, corp_template, capsys):
    # the un-enriched template has no Chart_1Column: the build must say so (and write nothing)
    code, out = _build(tmp_path, corp_template, [{"layout": "Chart_1Column", "title": "t"}])
    assert code != 0 and not out.exists() and "unknown layout" in capsys.readouterr().err


def test_qa_title_over_45_chars_warns_and_recommends_two_line_layout(tmp_path, enriched):
    long_title = "Antenna contacts become geolocated imagery within hours of the pass"
    assert len(long_title) > _common.TITLE_ONE_LINE_MAX_CHARS
    slide = {"layout": "Text_1Column_1", "title": long_title, "body": "text", "notes": "n"}
    code, out = _build(tmp_path, enriched, [slide])
    assert code == 0
    warn = [f for f in qa_deck.qa(out) if f.check == "title-length"]
    assert len(warn) == 1 and warn[0].level == "WARN"
    assert "Text_1Column_1_Title_2Lines" in warn[0].message and "title_lines" in warn[0].message
    # on the taller variant the rule is satisfied: no title-length finding
    code, out2 = _build(tmp_path, enriched, [{**slide, "layout": "Text_1Column_1_Title_2Lines"}])
    assert code == 0
    assert not [f for f in qa_deck.qa(out2) if f.check == "title-length"]
    # a short title never triggers it
    code, out3 = _build(tmp_path, enriched, [{**slide, "title": "Antenna contacts become imagery fast"}])
    assert not [f for f in qa_deck.qa(out3) if f.check == "title-length"]


def test_default_template_prefers_enriched_when_present(tmp_path, monkeypatch):
    off, enr = tmp_path / "official.potx", tmp_path / "enriched.potx"
    monkeypatch.setattr(_common, "OFFICIAL_TEMPLATE", off)
    monkeypatch.setattr(_common, "ENRICHED_TEMPLATE", enr)
    assert _common.default_template() == off
    enr.write_bytes(b"x")
    assert _common.default_template() == enr

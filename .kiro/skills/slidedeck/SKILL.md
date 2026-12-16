---
name: slidedeck
description: Build or edit a corporate-template PowerPoint deck in this repo by filling the template's real layouts and placeholders (python-pptx), never free text boxes or HTML-to-PPTX conversion. Use when creating a deck from Slidedecks/template/*.potx, writing a ghost deck or storyboard, inserting an awsdac architecture diagram or a native chart/table into a slide, editing text in an existing deck, or running the deck QA (overflow, off-theme, template bypass, rendered contact sheet).
---

# Slidedeck: template-bound decks

The corporate template decides fonts, colours and positions. The pipeline only FILLS its
layouts and placeholders. HTML, SVG and PNG are used only for rich visuals that go INTO a
picture or content placeholder.

Template: `Slidedecks/template/Updated_PowerPoint Corporate_EN2.potx` (Sopra Steria). Existing
`Slidedecks/AWS_Ground_Station_v16.pptx` is a content/style reference only, not a template.

Scripts live in `scripts/slidedeck/` and run with the default Windows Python (python-pptx,
PyMuPDF, Pillow, pywin32; PowerPoint is used for rendering). Tests run in the repo venv:
`./test_env/Scripts/python.exe -m pytest tests/test_slidedeck.py -q -p no:faulthandler`.

## Workflow

1. **Inspect the template** (once per template, or when it changes):
   ```
   python scripts/slidedeck/enrich_template.py     # (re)derive the enriched template, see below
   python scripts/slidedeck/inspect_template.py --out-dir Slidedecks/template/_inspect   # default: enriched template
   ```
   Read `layout_map.json` (exact layout names, placeholder idx/type/role/geometry, theme fonts and
   colours, `recommended` layout per slide type, `unmatched_slide_types`) and look at
   `layouts_contact_sheet.png`. Pick layouts by EXACT name from this map.
2. **Ghost deck**: write one line per slide: a full-sentence action title, the layout, and an
   evidence note (where the claim comes from). Show it to the user and get approval BEFORE building.
3. **Storyboard JSON** in `Slidedecks/storyboards/<deck>.json` (format: `Slidedecks/storyboards/README.md`,
   working example: `example.json`).
4. **Build into placeholders**:
   ```
   python scripts/slidedeck/build_deck.py Slidedecks/storyboards/<deck>.json -o Slidedecks/_build/<deck>.pptx
   ```
   Exit 2 with a list of errors on an unknown layout, content without a placeholder to hold it,
   a chart/table without `source`, or a picture without `alt`. Nothing is written on error.
5. **QA** (renders every slide through PowerPoint and writes a contact sheet):
   ```
   python scripts/slidedeck/qa_deck.py Slidedecks/_build/<deck>.pptx --out-dir Slidedecks/_build/qa/<deck>
   ```
   Exit 1 on any ERROR. Then OPEN `contact_sheet.png` and the slide PNGs and look at them: the
   metrics are estimates, the render is the evidence. Fix the storyboard (not the output) and rebuild.
6. **Deliver** the `.pptx` from `Slidedecks/_build/` (`*.pptx` and `_build/` are not committed).
   Report remaining `[TBD]` markers and QA warnings to the user.

Small text changes to an existing deck, without rebuilding it:
```
python scripts/slidedeck/build_deck.py --edit Slidedecks/_build/<deck>.pptx edits.json -o Slidedecks/_build/<deck>.pptx
```
`edits.json`: `[{"slide": 2, "placeholder": "title", "text": "New title"}, {"find": "old", "replace": "new"}, {"slide": 3, "notes": "..."}]`.
`placeholder` is a role (`title`, `subtitle`, `content`, ...) or an idx; the run formatting is kept.

## Guardrails (non-negotiable)

- The template decides fonts, colours and positions. Never set a font name or an RGB colour.
- One message per slide, stated as a full-sentence action title (a claim, not a label).
- Every chart and table has a source line. Every diagram should have one.
- Every content slide has speaker notes.
- Text is at least 10 pt. If it does not fit, cut words or split the slide; do not shrink fonts.
- Numbers come only from user data or repo docs. Anything unknown is `[TBD]`. Never invent a figure.
- Never patch the built deck with hand-placed text boxes. If the layout cannot hold the content,
  choose another layout or report the gap (QA treats a free text box as an ERROR).
- Règle de rédaction (propriétaire, supersede toute règle antérieure de neutralité/architecture) : 2026-12-16 : Ne pas rendre compte des passages en tant qu'événements (ni numéro, ni date, ni récit). L'architecture peut être décrite précisément. Les informations issues des passages peuvent servir d'exemples (ordres de grandeur, méthode de répétition générale, facture type), sans citer le passage. Ces exemples sont introduits par « à titre d'exemple » et étiquetés [retour d'expérience].
- Spell out acronyms on first use (for example Digital Intermediate Frequency (DigIF)).
- Check `layout_map.json` before using a layout: some are display layouts (for example
  `Back_Cover_1` is a 200 pt "Q&A" placeholder; any longer text overflows).

## Diagram, chart or table?

| Need | Use |
|------|-----|
| Show how AWS services connect (architecture, data flow) | `diagram` from an awsdac YAML |
| Compare quantities or show a trend from user data | native `chart` (editable, theme colours) |
| Exact values, status, or [TBD] cells | `table` |
| A photo or screenshot | `picture` (cropped to fit; `"fit": "fit"` to keep it whole) |

A chart or table needs real numbers. With no data, use a table with `[TBD]` cells, not a chart.

## awsdac diagram on a slide

Architecture diagrams are diagram-as-code. For the awsdac conventions, schema traps, the `-f`
overwrite flag and the version nuance, see `.kiro/skills/render-awsdac-diagram/SKILL.md`; they
are not repeated here.

1. Edit or create `docs/diagrams/<name>.yaml` as described in that skill (output
   `docs/diagrams/out/<name>.png`).
2. In the storyboard:
   ```json
   {"layout": "Text_1Column_1", "title": "One contact flows through four AWS stages",
    "diagram": {"source": "docs/diagrams/architecture.yaml", "alt": "Architecture diagram: ..."},
    "source": "docs/diagrams/architecture.yaml", "notes": "..."}
   ```
   `source` may also be a `.png` (used as is) or an `.svg` (converted to PNG with PyMuPDF).
3. `build_deck.py` re-renders the YAML with `awsdac <yaml> -o <png> -f` (from the repo root,
   stdin closed, 180 s timeout, so an overwrite prompt can never hang it) only when the PNG is
   missing or older than the YAML, then inserts the PNG into the picture placeholder if the layout
   has one, else into the content placeholder. The image is FITTED (aspect ratio kept, never
   cropped) and gets the alt text. The picture shape is named `diagram:<yaml>|<png>`.
4. QA flags `stale-diagram` (ERROR) when the PNG is older than its YAML, and warns when the
   embedded image differs from the PNG on disk (rebuild) or when the diagram labels would render
   under 10 pt (`diagram-legibility`). A wide, dense diagram on a 12 in content area is usually
   about 7 pt: make a simplified diagram for the slide, or split it, rather than shrinking text.

## Title rule: keep 34 pt, adapt the layout when necessary

The template's 34 pt title is never changed (no font or size override). A title of about 45
characters or fewer fits one line. Longer action titles are fine, but the storyboard must then pick
the layout whose title area is taller: `<layout>_Title_2Lines` (or set `"title_lines": 2` on the
slide, the builder swaps to that variant). In the variant the body, chart, table or picture is
shifted down, so nothing collides with the subtitle. QA emits WARN `title-length` for a title
above 45 characters on a one-line layout, naming the variant to use; a title that does not fit even
two lines is an ERROR `text-overflow`: shorten it. Practice: write the action title first, count
it, and adapt (shorten, or use the 2-line variant) instead of shrinking the font.

## Enriched template (never edit the official file)

`Slidedecks/template/Updated_PowerPoint Corporate_EN2.potx` stays untouched. `scripts/slidedeck/enrich_template.py`
derives `Slidedecks/template/Corporate_EN2_enriched.potx` from it by ADDING layouts (copied from
`Text_1Column_1`, theme fonts and colours only, inside the template margins):

| Layout | Placeholders (idx) |
|--------|--------------------|
| `Chart_1Column` | title, subtitle 24, chart 26, source 40 |
| `Chart_Text` | title, subtitle 24, chart 26 (left), text 25 (right), source 40 |
| `Table_1Column` | title, subtitle 24, table 27, source 40 |
| `Diagram_Full` | title, subtitle 24, picture 28 (large), source 40 |
| `Text_1Column_1_Title_2Lines`, `Chart_1Column_Title_2Lines`, `Chart_Text_Title_2Lines`, `Table_1Column_Title_2Lines`, `Diagram_Full_Title_2Lines` | same as the base, taller title, content shifted down |

```
python scripts/slidedeck/enrich_template.py            # official -> enriched (idempotent, re-run when the corporate template is refreshed)
python scripts/slidedeck/enrich_template.py --validate Slidedecks/template/Corporate_EN2_enriched.potx
python scripts/slidedeck/inspect_template.py --out-dir Slidedecks/template/_inspect   # refresh layout_map.json + contact sheet
```

The builder puts a chart into the chart placeholder, a table into the table placeholder, a
picture/diagram into the picture placeholder (fitted, never cropped) and the source line into the
source placeholder; no resized body strip. Template resolution: `--template` flag, else the
storyboard `template` field, else the enriched template if present, else the official one (the
body-geometry fallback below then applies).

## Known template facts and limits

- The OFFICIAL template has no chart/table/source placeholder type: with it, charts and tables are
  placed at the body placeholder geometry and the source line goes in that placeholder, resized to
  a 0.3 in strip. Use the enriched template to avoid this.
- A 34 pt title in a 0.5 in box holds one line (about 45 characters): see "Title rule" above.
- PowerPoint's "shrink text on overflow" is not applied to files written by python-pptx, so QA
  does not count on it.
- python-pptx cannot duplicate slides, read SVG/EMF, or open a `.potx` directly (the pipeline
  patches the content type in a temporary copy). `text_frame.text` collapses runs: the builder
  writes runs one by one.
- Rendering uses PowerPoint COM through a private instance (`DispatchEx`), always quit in a
  `finally`, and any leftover `POWERPNT.EXE` it started is killed. If the render step fails, the
  structural checks still run and the failure is reported as an ERROR.

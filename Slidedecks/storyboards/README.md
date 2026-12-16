# Storyboards

A storyboard is a JSON file that says WHAT goes on each slide. `scripts/slidedeck/build_deck.py`
turns it into a deck by filling the corporate template's real layouts and placeholders.
Workflow and guardrails: `.kiro/skills/slidedeck/SKILL.md`. Machine-readable shape:
`storyboard.schema.json`. Working example: `example.json`.

```
python scripts/slidedeck/build_deck.py Slidedecks/storyboards/example.json -o Slidedecks/_build/example.pptx
python scripts/slidedeck/qa_deck.py Slidedecks/_build/example.pptx
```

## Top level

| Key | Meaning |
|-----|---------|
| `template` | Template path (repo-relative). `--template` on the command line overrides it. Default when absent: `Slidedecks/template/Corporate_EN2_enriched.potx` if present, else the official `.potx`. |
| `deck` | `{"title", "author"}` written to the file properties. |
| `slides` | Ordered list of slide objects. |

## Slide object

| Key | Meaning |
|-----|---------|
| `layout` | EXACT layout name from `Slidedecks/template/_inspect/layout_map.json` (for example `Text_1Column_1`). Unknown names are an error. |
| `type` | Alternative to `layout`: `title`, `section`, `content`, `two-column`, `chart`, `table`, `closing`. Resolved to the template's recommended layout; an error if the template has none. |
| `title` | Full-sentence action title (the message of the slide). Template title is 34 pt and stays so: about 45 characters fit one line (see "Title length" below). |
| `title_lines` | `2` swaps the layout for its `<layout>_Title_2Lines` variant (taller title area, content shifted down). Equivalent to naming that layout. Ignored if the template has no such variant (QA then warns). |
| `subtitle`, `number` | Filled into the layout's subtitle / chapter-number placeholder; an error if the layout has none. |
| `headings` | List of column headings, in reading order. |
| `body` | Text: a string, or a list of bullets. `**Lead-in:**` makes bold lead-in runs. A bullet may be `{"text": "...", "level": 1}`. |
| `columns` | One entry per content placeholder, left to right, top to bottom. Each entry is a body value or `{"chart"|"table"|"picture"|"diagram": ...}`. Do not combine with `body`/`chart`/... |
| `chart` | `{"type": "column|bar|stacked_column|stacked_bar|line|pie", "categories": [...], "series": [{"name", "values", "number_format"?}], "title"?, "data_labels"?, "number_format"?, "alt"?}`. Theme colours only. Requires `source`. |
| `table` | `{"columns": [...], "rows": [[...]], "alt"?}`. `null` cells become `[TBD]`. Sized to the placeholder. Requires `source`. |
| `picture` | `{"path", "alt", "fit"?: "crop"\|"fit"}`. Goes into the picture placeholder, else the content placeholder. Default: cropped to fill. |
| `diagram` | `{"source": "docs/diagrams/x.yaml" \| "path/to.png" \| "x.svg", "alt"?}`. A YAML is rendered with awsdac when its PNG is missing or older. Always fitted (never cropped). |
| `source` | Source line, written as `Source: ...` (10 pt) in the body placeholder (under a chart/table/diagram). Required for `chart` and `table`. |
| `notes` | Speaker notes. Required on content slides (QA ERROR when missing). |

Rules the builder enforces (exit code 2, nothing written): unknown layout; content with no
placeholder to hold it; more than one content object without `columns`; chart/table without
`source`; picture without `alt`; chart series whose values do not match the categories.
Unused empty placeholders are removed; the template's sample slides are dropped.

## Title length: keep 34 pt, adapt when necessary

The 34 pt title is never shrunk. About 45 characters or fewer fit one line. For a longer title
choose the `_Title_2Lines` variant of your layout (for example `Chart_1Column_Title_2Lines`) or set
`"title_lines": 2`; QA gives WARN `title-length` above 45 characters on a one-line layout and names
the variant. More than two lines is an ERROR: shorten the title.

## Enriched layouts (chart, table, diagram, source)

With `Corporate_EN2_enriched.potx` (built by `scripts/slidedeck/enrich_template.py`) use:
`Chart_1Column` (`chart`), `Chart_Text` (`chart` + `body`, chart left, text right), `Table_1Column`
(`table`), `Diagram_Full` (`diagram` or `picture`), each with a dedicated `source` placeholder, plus
a `_Title_2Lines` variant of each and of `Text_1Column_1`. The object goes into its native
placeholder; `source` into the source placeholder.

## Conventions

- Numbers only from user data or repo docs; unknown values are `"[TBD]"` (or `null` in a table).
- Titles are claims ("Spot jobs cut cost per contact"), not labels ("Costs").
- Keep text short: the template's body area is 12 in x 4.9 in at 18 pt (about 8 lines).
- Edit an existing deck's text with `build_deck.py --edit` instead of rebuilding when only wording changes.

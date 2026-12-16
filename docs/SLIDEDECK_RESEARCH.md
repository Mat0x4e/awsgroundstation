# Slide deck production with a corporate template: research and decision

Date: 2026-12-16. Status: decision taken, pipeline being built.

This document records why the repo builds PowerPoint (PPTX) decks the way it does. The
how-to lives in the skill `.kiro/skills/slidedeck/SKILL.md`; the scripts are in
`scripts/slidedeck/`.

## Question

How do we best produce `.pptx` decks that follow the corporate template, using an agentic
integrated development environment (IDE)?

## The two approaches compared

### Approach A: constrained HTML, then PPTX

Each slide is a constrained HTML page (for example 1600x900). A converter (dom-to-pptx,
html2pptx, pptxgenjs-jsx) renders it in Chromium, measures each element and writes native
PowerPoint shapes and text boxes.

- Source of truth: the HTML and Cascading Style Sheets (CSS).
- Result: free-floating shapes on a blank layout. Editable, but not tied to any slide master.
- Corporate template: imitated in CSS (logo, footer, fonts, colours).
- Strengths: full visual freedom, models write HTML well, fast browser preview, good for
  dense custom graphics.
- Weaknesses: complex CSS degrades, some elements become images, titles are not real title
  placeholders (outline view and accessibility are lost), and the deck does not follow a
  template update.

### Approach B: template-bound (layouts and placeholders)

The script opens the real template (`.potx`), reads its layouts and placeholders, and fills
them from a structured source (storyboard JSON). Slides inherit from the slide master.

- Source of truth: the template's slide master plus a content file holding only words and
  numbers.
- Result: real title and body placeholders, native charts in theme colours, footer and logo
  from the layout.
- Corporate template: used directly. Fonts, colours and positions come from the template.
- Strengths: on-brand by construction, restyles cleanly when the template changes, editable
  normally in PowerPoint, reviewable diffs in git.
- Weaknesses: limited to the template's layouts, needs tooling (inspector, QA loop), custom
  diagrams need a separate path.

| | A: HTML to PPTX | B: Template-bound |
|---|---|---|
| Controls the look | Your CSS | The corporate template |
| Slide structure in PPTX | Loose shapes | Real placeholders |
| Brand fidelity | Imitated | Exact |
| Survives a template update | No | Yes |
| Custom diagrams | Strong | Weak, hence the hybrid |
| Best for | One-off, design-heavy slides | Recurring corporate decks |

## Decision

Approach B is the backbone. Approach A is not used for slide structure. Rich visuals are
produced separately and inserted into a picture or content placeholder:

- AWS architecture diagrams: awsdac (diagram-as-code, `docs/diagrams/*.yaml`, PNG output).
  See `.kiro/skills/render-awsdac-diagram/SKILL.md`.
- Charts PowerPoint can draw: native charts, never images.
- Other graphics: SVG or PNG made elsewhere.

Reasons for using the official template, not an existing deck such as
`Slidedecks/AWS_Ground_Station_v16.pptx`: a finished deck carries one-off slides and drift;
the official template has the full layout set; a brand refresh only requires swapping the
template and rebuilding from the same storyboards. The v16 deck is kept as content and style
reference only.

## Workflow

1. Inspect the template: layouts, placeholders, theme fonts and colours, plus a contact sheet.
   Note slide types with no matching layout.
2. Write the storyline: one governing thought, then a "ghost deck" (one full-sentence action
   title per slide with its layout and evidence). The user approves before any slide is built.
3. Write the storyboard JSON (kept in git under `Slidedecks/storyboards/`).
4. Build by filling placeholders. Never patch the output with hand-placed text boxes.
5. Run quality assurance (QA): render every slide, check overflow, overlaps, off-theme fonts
   and colours, empty placeholders, leftover placeholder text, missing sources and notes,
   stale diagrams. A fresh look at the rendered images is mandatory.
6. Deliver the deck, the contact sheet and a short note.

Existing decks are edited in place, never rebuilt from scratch: copying slides into a new file
silently drops the slide masters.

## Local environment findings (2026-12-16)

- Python 3.14.6, python-pptx 1.0.2, PyMuPDF and pywin32 are installed.
- Microsoft PowerPoint is installed; LibreOffice and poppler are not. Rendering therefore goes
  through PowerPoint automation (COM) for the PDF export and PyMuPDF for the PNG conversion.
- python-pptx cannot open `.potx` directly (content type) and cannot duplicate slides or read
  SVG/EMF template art.

## Decisions of 2026-12-16 (after the first pipeline build)

- Titles: keep the template's 34 pt. A title of about 45 characters or fewer fits one line.
  Longer titles use a layout variant with a taller title area ("adapt when necessary").
- Chart, table, diagram and source placeholders: enrich the template, never edit the official
  file. `scripts/slidedeck/enrich_template.py` derives an enriched copy that is re-runnable
  when the corporate template is refreshed.
- Diagram legibility: the user accepts the current, lower diagram quality for now.
- Rendering: PowerPoint (COM automation) stays the only renderer. An alternate renderer was
  considered and abandoned (see below).
- Pytest runs with `-p no:faulthandler` (harmless PowerPoint COM message).

## Possible future studies (not planned)

1. Diagram label-size QA gate: estimate each diagram's label size at its placed size and treat
   under 10 pt as an error, except on slides marked as appendix.
2. Layered awsdac diagrams: a context view, a data-flow view and a detail view, each its own
   YAML with about 12 nodes or fewer (one message per slide). Keep the full diagram for an
   appendix slide on the full-size diagram layout. Cropping regions of one big diagram was
   judged fragile and loses context.

## Considered and abandoned

- LibreOffice headless as an optional renderer backend (cross-platform, usable in continuous
  integration). Abandoned: Tahoma is not available on Linux, so text-fit checks would be
  unreliable, and it needs a separate install. Other options reviewed and rejected: Aspose.Slides
  (commercial, watermark in evaluation) and Microsoft Graph conversion through OneDrive (uploads
  corporate content to the cloud).

## Python-pptx and PPTX gotchas worth remembering

Sourced from Anthropic's pptx skill:

- Setting `text_frame.text` collapses runs; set `run.text` instead.
- Use theme fonts and colours; do not hard-code them.
- Do not shrink text to make it fit: cut words or split the slide.
- A deck from a template must be schema-validated against the template, not in isolation.
- Delete a slide's timing element when deleting an animated shape, or PowerPoint offers a repair.

## Sources

- Anthropic pptx skill: https://github.com/anthropics/skills/blob/main/skills/pptx/SKILL.md
- OneWave template-deck-builder: https://github.com/OneWave-AI/claude-skills/blob/main/template-deck-builder/SKILL.md
- pptx-from-layouts skill: https://github.com/tristan-mcinnis/pptx-from-layouts-skill
- Markdown to PPTX command line: https://github.com/pseudosavant/markdown-pptx
- dom-to-pptx: https://github.com/atharva9167j/dom-to-pptx
- html2pptx: https://github.com/GX-Alex/html2pptx
- pptxgenjs-jsx: https://github.com/artifact-kit/pptxgenjs-jsx
- HTML export caveats: https://dev.to/lingchen865dev/exporting-html-presentations-to-pptx-in-the-browser-notes-for-front-end-developers-31g2
- Claude for PowerPoint add-in: https://claude.com/docs/office-agents/powerpoint

Content was rephrased for compliance with licensing restrictions. The HTML converter claims
come from repository descriptions and were not tested here.

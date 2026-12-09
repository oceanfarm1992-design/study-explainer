---
name: study-explainer
description: Turn uploaded study material (.pptx .docx .pdf .md .txt) into a narrated explainer video, using ONLY what the notes say. Use when the user asks for an explainer/lecture/summary video from notes, slides or a document.
---

# Study explainer video (grounded in the notes only)

When the user gives study material (.pptx .docx .pdf .md .txt) and wants an explainer video, use the
`study-explainer` MCP tools. You write the script; the tools check it against the notes, speak it with the
local Kokoro voice, and render the MP4 on the user's computer.

### Workflow
0. `check_setup()` first, every session. It lists CPU, RAM, GPU and whether the Kokoro models are present. If models are missing, run `study-explainer install-models`. Render at the size it recommends (`fast=True` = 720p on weaker PCs); use all of it on a capable PC (1080p).
1. `extract_source(file_path)` - returns numbered source units `[S1]`, `[S2]`... Read ALL of them.
2. Write `script_json` (format in the `save_script` tool description). Group related units into scenes of 2-5 points.
3. `save_script(project, script_json)` - the grounding gate. Fix every ERROR it lists and call again until it passes.
   Treat every `warn` as something to re-check against the source.
4. `render_video(project)` - takes a few minutes. Tell the user the path of `explainer.mp4`.
5. Tell the user which source units the video did NOT cover (the gate lists them).

### Choosing animations (`layout` on each scene)
- `list` (default): points slide in one at a time; earlier ones dim. Safe for anything.
- `cards`: items that are parallel categories or a short set (e.g. "four sources", "five duties"). 2-6 points.
- `flow`: numbered steps joined by a connector that draws itself. Use ONLY when the notes themselves give an order
  or sequence (numbered steps, "first... then..."). Never invent an order. 2-7 points.
- `equation`: terms assemble into a formula `A = B - C`. Use ONLY when the notes define A from B and C. Give every
  point after the first an `op` (`=`, `+`, `-`, `x`, `/`); the gate rejects an operator the cited text does not
  express in words (e.g. `-` needs "deducting", "less", "difference"...). First point = the result (A). 2-5 points.
- `tree`: first point is the parent, the rest branch out of it. Use ONLY when the notes say these items belong under
  it (e.g. "four sources of income: ..."). 2-7 points.
- Captions: the narration is also shown word by word at the bottom, following the voice. Write narration you are happy
  to see on screen.
- `chip` (optional, on any point): a short tag copied from the notes, such as a section number, deadline or amount.
- Animation shows what the notes say more clearly; it never adds content. Anything on screen is checked like narration.

### Hard rules (the study notes are the ONLY source of truth)
- Use only what the notes say. No outside knowledge, no background, no definitions you "know", no current-law or
  textbook corrections, even if you are sure the notes are incomplete or wrong.
- No examples, analogies, numbers, dates, deadlines, names or scenarios that are not in the notes. Do not write
  "for example", "imagine", "typically", "generally" unless the cited text itself does.
- Every point cites the units it came from (`cites`) and carries `evidence`: exact phrases copied from those units.
- Explain by restating and organising what the notes say (plain words, order, emphasis). If the notes give only a
  bare list, narrate the list; do not invent the explanation behind it.
- If the notes look wrong, garbled or contradictory (typos, missing items, numbering gaps), keep the notes' wording
  or leave that item out, and list the issue for the user. Never silently fix it.
- If something is unclear, ask the user rather than filling the gap.
- Do not render, and do not claim the video is accurate, until `save_script` passes.

# study-explainer

Give Claude Code or Codex a study file (slides, Word, PDF, Markdown, text) and get back a narrated explainer
video. **The video says only what your notes say.** The voice is generated on your own computer by the
[Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) text-to-speech model, so audio never leaves your machine.

```
your notes ──► extract (numbered units S1, S2…) ──► agent writes script, citing units
                                                       │
                     ┌─────────────────────────────────┘
                     ▼
              grounding gate  ──fail──► agent fixes script
                     │ pass
                     ▼
        Kokoro voice (local) + frames + ffmpeg ──► explainer.mp4
```

## Install (one command)

Requires Python 3.10-3.13 (the Kokoro voice has no packages for 3.14 yet; if your default Python is newer, the
installer uses an installed 3.10-3.13 automatically) and, for the agent part, [Claude Code](https://claude.com/claude-code) and/or Codex.

```bash
git clone https://github.com/oceanfarm1992-design/study-explainer
cd study-explainer
python install.py          # Windows: py install.py
```

The installer: creates a private `.venv`, installs the package, downloads the Kokoro model files (~350 MB, once,
SHA-256 verified) to `~/.study-explainer/models`, registers the MCP server with Claude Code (`claude mcp add`)
and/or Codex (`codex mcp add`), installs the instructions (Claude skill / `~/.codex/AGENTS.md`), and runs a speech
test. ffmpeg is bundled through `imageio-ffmpeg`, or your system ffmpeg is used if present.
Flags: `--no-register`, `--no-model`, `--claude-only`, `--codex-only`, `--share-feedback` / `--no-share`.
Re-running is safe. At the end it asks (default **no**) whether to share anonymous feedback; see [Privacy](#privacy).

## Use

In Claude Code or Codex, in any folder:

> Make an explainer video from `lecture3.pptx`

The agent calls the tools in order, fixes whatever the grounding gate rejects, renders, and tells you where
`explainer.mp4` is (inside `study-explainer-projects/<name>/`) and which parts of your notes it did not cover.

No agent? The same steps work from the terminal (you or any LLM supplies `script.json`):

```bash
study-explainer extract lecture3.pptx            # -> source.json
# write study-explainer-projects/lecture3/script.json  (see examples/sample_script.json)
study-explainer validate lecture3                # grounding gate
study-explainer render lecture3 --voice af_heart # add --fast for 720p
```

Other commands: `study-explainer voices`, `doctor`, `install-models`, `prefs`, `feedback`, `lessons`, `share-preview`.
`render` also takes `--motion auto|smooth|normal|low|off` and `--theme midnight|paper|chalk`. Supported inputs: `.pptx .docx .pdf .md .txt`
(scanned PDFs and image-only slides need OCR first; the tool refuses to guess). Pictures in slides, Word files and
PDFs are extracted too; see [Pictures from your notes](#pictures-from-your-notes).

## Hardware check

The agent runs `check_setup` first (or you run `study-explainer doctor`). It reads your CPU cores, RAM and GPU, then picks the render size: capable PCs get 1080p, weaker ones 720p. The Kokoro voice and the 2D style need only a CPU.

## Animations and captions

Every point animates in as it is spoken, and the narration appears word by word at the bottom, following the voice
(word timing is estimated from the speech, so expect it to be close, not frame-exact). Each scene picks a layout:

| layout | shows | use only when the notes... |
|---|---|---|
| `list` (default) | points slide in, earlier ones dim | (always safe) |
| `cards` | a grid of cards that pop in | list parallel items |
| `flow` | numbered steps joined by a connector that draws itself | give an order |
| `equation` | terms assemble into `A = B - C` | define A from B and C (operators are checked) |
| `tree` | a parent with branches growing out of it | say the items belong under it |
| `image` | a picture from your notes beside the points | cite the slide/page the picture is on |

Animation changes how the notes are shown, never what they say; on-screen text goes through the same grounding gate
as the narration.

Nothing sits still: the background drifts slowly, the camera pushes in gently across each scene, the point being
spoken gets an underline and a pulse when the voice says a word of its heading, cards flip in, and scenes change with
a wipe. `motion` sets how smooth the quiet parts are (`smooth` 15 fps, `normal` 10, `low` 5, `off` = still holds,
fastest); `auto` picks smooth at 1080p and normal at 720p. Three themes: `midnight` (dark), `paper` (light), `chalk`.

## Pictures from your notes

`extract` keeps the pictures in each slide, Word section and PDF page, tied to that unit (`S3-img1`). It drops
icon-sized pictures, thin lines and logos that repeat on most slides. For PDFs it also keeps a snapshot of each page
(`S4-page`, up to 80 pages), because many PDF diagrams are drawn as shapes and cannot be pulled out as a picture.

A scene with `"layout": "image", "image": "S3-img1"` shows the picture beside up to four points, labelled with where
it came from. The gate only allows a picture from a unit that the scene cites, and the narration must still come from
the unit's text: the agent may look at a picture to judge whether it helps, but it never describes what only the
picture shows.

## Preferences and feedback (it learns your style)

The tool remembers, on your computer only (`~/.study-explainer/`):

- **Preferences**: voice, speed, theme, motion, quality, layouts you like or avoid, and style wishes such as
  "short scenes". Say them to the agent ("always use the light theme") or run
  `study-explainer prefs --set theme=paper speed=0.9`.
- **Feedback**: after each video the agent asks for a 1-5 rating and what to change. `study-explainer lessons` shows
  what it has learned, for example "often too fast" or "cards are in your best-rated videos". The agent reads this
  before writing the next script.

It learns style and pacing, never facts: nothing from one set of notes is used in another video.

## How "no hallucination" is enforced

1. **Source units.** Your file becomes numbered units (a slide, a page, a block). Only these count as truth.
2. **Citations + evidence.** Every point in the script names the units it comes from and must include exact quotes
   copied from them. A quote that is not verbatim in the cited text is an error.
3. **Mechanical gate (`ground.py`).** Before any rendering, every number/date (digits or words), every
   "for example / imagine / typically" framing, and every content word in the narration and on-screen text must be
   supported by the cited units. Failures are listed so the agent can fix them; rendering is refused until clean.
4. **Instructions to the agent** (`AGENTS.md` / the Claude skill) forbid outside knowledge, invented examples and
   silent "corrections" of errors in your notes, and require a list of anything left out.
5. **Traceability.** Each frame shows `Source: slide 7` for the point on screen.

Be honest about the limits: the gate catches invented facts, numbers, examples and vocabulary, but it cannot prove a
paraphrase keeps the exact meaning. Skim the video against your notes, especially for exams or legal/medical material.
Use `--strict` (tighter wording match) when stakes are high.

## Privacy

Voice synthesis and rendering are local. The script is written by whichever agent you use, so the text of your notes
goes to that agent's provider just as it does when you paste notes into it.

**Anonymous feedback (opt-in, off by default).** If you say yes at install (or run
`study-explainer prefs --set share_feedback=true`), each rating you give also sends a small anonymous summary to the
maintainers so the tool can improve for everyone: the rating, feedback tags, which layouts/theme/motion/speed the
video used, its length, the input file type, your PC's render tier, and counts of grounding-check error kinds. Your
written comments are included only if you also set `share_comments=true`. Your notes, scripts, file and project
names, audio and video are never sent, and nothing identifies you or your computer. `study-explainer share-preview`
prints exactly what would be sent. If no feedback server is configured, the summary is only saved to
`~/.study-explainer/outbox/` for you to share by hand. Turn it off any time with `share_feedback=false`.

## Layout

```
install.py                 one-step installer
AGENTS.md / CLAUDE.md      agent instructions (Codex / Claude Code)
.claude/skills/...         the same as a Claude skill
src/study_explainer/       extract.py ground.py tts.py anim.py render.py models.py mcp_server.py cli.py
                           prefs.py (local preferences + feedback)  share.py (opt-in anonymous feedback)
examples/                  sample notes + a script that passes the gate
tests/                     pytest suite (gate, pictures, animation, preferences, sharing)
ROADMAP.md                 what is done and what is next
```

## Licences

Code: MIT. Kokoro model and voices: Apache-2.0 (via [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx)).
ffmpeg (via imageio-ffmpeg) and pdfium (via pypdfium2, Apache-2.0 / BSD-3) keep their own licences.

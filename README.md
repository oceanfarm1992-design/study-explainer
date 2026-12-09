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

Requires Python 3.10+ and, for the agent part, [Claude Code](https://claude.com/claude-code) and/or Codex.

```bash
git clone https://github.com/oceanfarm1992-design/study-explainer
cd study-explainer
python install.py          # Windows: py install.py
```

The installer: creates a private `.venv`, installs the package, downloads the Kokoro model files (~350 MB, once,
SHA-256 verified) to `~/.study-explainer/models`, registers the MCP server with Claude Code (`claude mcp add`)
and/or Codex (`codex mcp add`), installs the instructions (Claude skill / `~/.codex/AGENTS.md`), and runs a speech
test. ffmpeg is bundled through `imageio-ffmpeg`, or your system ffmpeg is used if present.
Flags: `--no-register`, `--no-model`, `--claude-only`, `--codex-only`. Re-running is safe.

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

Other commands: `study-explainer voices`, `doctor`, `install-models`. Supported inputs: `.pptx .docx .pdf .md .txt`
(scanned PDFs and image-only slides need OCR first; the tool refuses to guess).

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

Animation changes how the notes are shown, never what they say; on-screen text goes through the same grounding gate
as the narration.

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

## Layout

```
install.py                 one-step installer
AGENTS.md / CLAUDE.md      agent instructions (Codex / Claude Code)
.claude/skills/...         the same as a Claude skill
src/study_explainer/       extract.py ground.py tts.py anim.py render.py models.py mcp_server.py cli.py
examples/                  sample notes + a script that passes the gate
tests/                     pytest suite for the gate
```

## Licences

Code: MIT. Kokoro model and voices: Apache-2.0 (via [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx)).
ffmpeg (via imageio-ffmpeg) keeps its own licence.

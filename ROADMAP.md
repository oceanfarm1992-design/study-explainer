# Roadmap

What users asked for, and where each piece stands. The rule behind all of it: the video says only what the notes
say. Motion, pictures and learning change *how* things are shown, never *what* is claimed.

## Done

- **Livelier animation.** Drifting background with soft glows and particles, a gentle camera push-in across each
  scene, an underline and pulse when the narration says a word of the point's heading, card flips, depth shadows,
  wipes between scenes, and fades in and out. `motion` levels trade smoothness for render time.
- **Themes.** `midnight` (dark), `paper` (light), `chalk` (chalkboard).
- **Pictures from the source file.** Pictures from .pptx, .docx and .pdf are extracted per unit (logos, icons and
  thin lines are dropped), plus whole-page snapshots for PDFs. New `image` layout. The gate only allows a picture
  from a cited unit.
- **Learning your style (local).** Saved preferences, a 1-5 rating plus comments after each video, and a
  summary of lessons the agent reads before writing the next script.
- **Opt-in anonymous feedback.** Off by default; the installer asks. Sends only ratings, tags and settings, never
  notes content.
- **Faster rendering at scale.** Frames stream straight into ffmpeg (no PNG files on disk), and frame counts follow
  the running total of time, so sound and picture stay in sync however long the video is.
- **Installer picks a supported Python** when the default one is too new for the Kokoro voice.

## Next

1. **Feedback collector (maintainers).** Set `DEFAULT_ENDPOINT` in `src/study_explainer/share.py` to a small
   HTTPS endpoint (for example a Cloudflare Worker or a Supabase table) and review what arrives each week. Until
   then, opted-in feedback is kept in each user's `~/.study-explainer/outbox/`.
2. **Crop part of a PDF page** (`S4-page` + a crop box) so a single figure can be shown instead of the whole page.
3. **More layouts**, each with its own gate rule: `compare` (two columns, only when the notes contrast two things),
   `timeline` (only when the notes give dates), `big-number` (one figure from the notes).
4. **Optional quiet background music** (bundled, licence-free), off by default.
5. **High-quality 3D mode** (camera moving through cards in 3D space) using a headless browser with Three.js, only
   on PCs the hardware check marks as strong, falling back to 2D automatically. 3D *models* of the subject (organs,
   molecules) are out of scope: they would show detail the notes do not contain.

## Not planned

- Learning facts from one user's notes for another video or another user.
- Collecting notes, scripts, audio or video, with or without consent.

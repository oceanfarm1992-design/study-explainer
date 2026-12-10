import io
import json

import pytest
from PIL import Image

from study_explainer import ground, prefs, share
from study_explainer.anim import Canvas, set_theme
from study_explainer.extract import extract, save_source
from study_explainer.render import emphasis_times, frame_plan, resolve_motion


def _png(w=400, h=300, color=(200, 60, 60)):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    buf.seek(0)
    return buf


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDY_EXPLAINER_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("STUDY_EXPLAINER_FEEDBACK_URL", raising=False)
    return tmp_path / "home"


# ---------- pictures from source files ----------
def test_pptx_pictures_are_extracted_and_tied_to_their_slide(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    for i in range(2):
        s = prs.slides.add_slide(prs.slide_layouts[5])
        s.shapes.title.text = f"Slide title {i}"
    prs.slides[1].shapes.add_picture(_png(), Inches(1), Inches(2))
    prs.slides[1].shapes.add_picture(_png(40, 40), Inches(5), Inches(2))  # icon-sized: dropped
    f = tmp_path / "deck.pptx"
    prs.save(f)
    src = extract(f)
    assert [im["id"] for im in src["images"]] == ["S2-img1"]
    assert src["images"][0]["unit"] == "S2" and src["images"][0]["locator"] == "slide 2"
    proj = tmp_path / "proj"
    save_source(src, proj)
    saved = json.loads((proj / "source.json").read_text())
    assert "_blobs" not in saved and (proj / saved["images"][0]["file"]).exists()


def test_repeated_logo_is_dropped(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    for i in range(4):
        s = prs.slides.add_slide(prs.slide_layouts[5])
        s.shapes.title.text = f"Topic {i}"
        s.shapes.add_picture(_png(300, 200, (10, 10, 200)), Inches(8), Inches(0))
    f = tmp_path / "logo.pptx"
    prs.save(f)
    assert extract(f)["images"] == []


def test_docx_pictures_follow_their_section(tmp_path):
    from docx import Document

    doc = Document()
    doc.add_heading("Cells", 1)
    doc.add_paragraph("A cell is the basic unit of life.")
    doc.add_picture(_png())
    doc.add_heading("Tissues", 1)
    doc.add_paragraph("Tissues are groups of cells.")
    f = tmp_path / "notes.docx"
    doc.save(f)
    src = extract(f)
    assert len(src["images"]) == 1
    unit = next(u for u in src["units"] if u["id"] == src["images"][0]["unit"])
    assert "basic unit of life" in unit["text"]


def _img_case():
    src = {"file": "n.pptx", "units": [
        {"id": "S1", "locator": "slide 1", "text": "The heart pumps blood around the body."},
        {"id": "S2", "locator": "slide 2", "text": "Lungs take in oxygen."}],
        "images": [{"id": "S1-img1", "unit": "S1", "locator": "slide 1", "kind": "picture", "file": "images/S1-img1.png"}]}
    pt = {"head": "The heart", "narration": "The heart pumps blood around the body.", "cites": ["S1"],
          "evidence": ["The heart pumps blood"]}
    scr = {"scenes": [{"title": "The heart", "layout": "image", "image": "S1-img1", "points": [pt]}]}
    return scr, src


def test_image_from_cited_unit_passes():
    scr, src = _img_case()
    rep = ground.validate(scr, src)
    assert rep.ok, rep.errors


def test_image_from_uncited_unit_fails():
    scr, src = _img_case()
    src["images"][0].update(id="S2-img1", unit="S2", locator="slide 2")
    scr["scenes"][0]["image"] = "S2-img1"
    assert any("no point in this scene cites" in e for e in ground.validate(scr, src).errors)


def test_unknown_or_missing_image_fails():
    scr, src = _img_case()
    scr["scenes"][0]["image"] = "S9-img4"
    assert any("not one of the pictures" in e for e in ground.validate(scr, src).errors)
    del scr["scenes"][0]["image"]
    assert any("needs an `image`" in e for e in ground.validate(scr, src).errors)


def test_bad_theme_fails():
    scr, src = _img_case()
    scr["theme"] = "neon"
    assert any("theme must be" in e for e in ground.validate(scr, src).errors)


# ---------- animation ----------
@pytest.mark.parametrize("theme", ["midnight", "paper", "chalk"])
@pytest.mark.parametrize("layout", ["list", "cards", "flow", "tree", "image"])
def test_every_layout_draws_with_motion(tmp_path, theme, layout):
    set_theme(theme)
    pic = tmp_path / "p.png"
    Image.new("RGB", (500, 300), (90, 140, 200)).save(pic)
    pts = [{"head": f"Point {i}", "detail": "Some detail text", "chip": "S1" if i == 0 else ""} for i in range(3)]
    sc = {"title": "Scene", "tag": "Tag", "image": "S1-img1", "points": pts}
    cv = Canvas(640, 360, assets={"S1-img1": {"path": str(pic), "locator": "slide 1"}})
    for p in (0.0, 0.5, 1.0):
        fx = dict(t=3.0, zoom=1.03, ul=p, pulse=p, wipe=(p, "in"), fade=0.5 + p / 2)
        im = cv.frame(sc, 2, 3, 1, p, ["slide 1"] * 3, layout, "credit", (["word", "two"], 1), fx)
        assert im.size == (640, 360)
    set_theme("midnight")


def test_wipe_out_end_and_wipe_in_start_are_fully_covered():
    set_theme("midnight")
    cv = Canvas(320, 180)
    sc = {"title": "S", "points": [{"head": "A"}]}
    a = cv.frame(sc, 1, 2, 0, 1.0, [""], "list", "", None, {"wipe": (1.0, "out")})
    b = cv.frame(sc, 2, 2, 0, 0.0, [""], "list", "", None, {"wipe": (0.0, "in")})
    ca, cb = a.getcolors(), b.getcolors()
    assert len(ca) == 1 and ca == cb


def test_frame_plan_holds_quiet_parts_at_lower_rate():
    plan = frame_plan(90, 0, 0.0, 3.0, 21, 10, False, False, [0.5], [])
    assert all(plan[:21])            # entrance at full rate
    assert sum(plan[21:]) < 69 / 2   # quiet hold redrawn far less often
    off = frame_plan(90, 0, 0.0, 3.0, 21, 0, False, False, [], [])
    assert sum(off[21:]) == 0


def test_motion_levels():
    assert resolve_motion("auto", (1920, 1080)) == 15 and resolve_motion("auto", (1280, 720)) == 10
    assert resolve_motion("off", (1920, 1080)) == 0
    with pytest.raises(ValueError):
        resolve_motion("wild", (1920, 1080))


def test_emphasis_only_on_words_already_on_screen():
    words = "Evaporation is driven by heat from the sun.".split()
    starts = [i * 0.3 for i in range(len(words))]
    times = emphasis_times({"head": "Evaporation", "chip": "sun"}, words, starts)
    assert times == [0.0, starts[-1]]


# ---------- preferences, feedback, sharing ----------
def test_preferences_roundtrip_and_validation(home):
    assert prefs.load()["theme"] == "midnight"
    prefs.save({"theme": "paper", "speed": "0.9", "prefer_layouts": "cards"})
    p = prefs.load()
    assert p["theme"] == "paper" and p["speed"] == 0.9 and p["prefer_layouts"] == ["cards"]
    with pytest.raises(ValueError):
        prefs.save({"theme": "neon"})
    with pytest.raises(ValueError):
        prefs.save({"feedback_endpoint": "http://insecure.example"})


def test_feedback_shapes_lessons(home):
    prefs.log_usage({"event": "render", "project": "bio", "layouts": ["cards", "list"], "speed": 1.0})
    prefs.add_feedback("bio", 2, "too fast and boring", ["too_fast", "boring"])
    prefs.log_usage({"event": "render", "project": "bio2", "layouts": ["cards"], "speed": 1.0})
    prefs.add_feedback("bio2", 2, "", ["too_fast"])
    text = prefs.lessons()
    assert "too_fast (2)" in text and "too fast" in text.lower() and "poorly rated" in text


def test_sharing_is_off_by_default_and_payload_is_anonymous(home):
    prefs.log_usage({"event": "render", "project": "secret-exam-notes", "layouts": ["list"]})
    entry = prefs.add_feedback("secret-exam-notes", 4, "the mitochondria scene was great", ["good_pace"])
    assert share.send(entry).startswith("not shared")
    payload = json.dumps(share.build_payload(entry))
    assert "secret-exam-notes" not in payload and "mitochondria" not in payload
    assert '"rating": 4' in payload


def test_opted_in_without_server_goes_to_outbox(home):
    prefs.save({"share_feedback": True})
    entry = prefs.add_feedback("p", 5, "", [])
    status = share.send(entry)
    assert "saved for sharing" in status
    assert len(list((home / "outbox").glob("*.json"))) == 1

import copy
import json
from pathlib import Path

from study_explainer import ground
from study_explainer.extract import extract

EX = Path(__file__).resolve().parent.parent / "examples"


def load():
    return extract(EX / "sample_notes.md"), json.loads((EX / "sample_script.json").read_text())


def test_grounded_sample_passes():
    src, scr = load()
    rep = ground.validate(scr, src)
    assert rep.ok, rep.errors


def errors(mut):
    src, scr = load()
    scr = copy.deepcopy(scr)
    mut(scr)
    return ground.validate(scr, src).errors


def test_invented_number_fails():
    e = errors(lambda s: s["scenes"][1]["points"][0].update(narration="Evaporation changes liquid water into water vapour at 100 degrees."))
    assert any("'100'" in x for x in e)


def test_invented_example_fails():
    e = errors(lambda s: s["scenes"][1]["points"][1].update(narration="Condensation happens when water vapour cools. For example, a cold glass of lemonade."))
    assert any("for example" in x for x in e)


def test_outside_facts_fail():
    e = errors(lambda s: s["scenes"][1]["points"][0].update(narration="Evaporation is when chlorophyll in leaves releases transpiration into the atmosphere."))
    assert any("not found in cited source" in x for x in e)


def test_missing_or_bad_cites_fail():
    e = errors(lambda s: s["scenes"][2]["points"][0].update(cites=[]))
    assert any("no `cites`" in x for x in e)
    e = errors(lambda s: s["scenes"][2]["points"][0].update(cites=["S99"]))
    assert any("unknown unit" in x for x in e)


def test_fake_evidence_fails():
    e = errors(lambda s: s["scenes"][2]["points"][0].update(evidence=["water falls only at night"]))
    assert any("evidence not found verbatim" in x for x in e)


def test_number_words_match_digits():
    assert ground.numbers_in("twenty-four of two thousand and seventeen") >= {"24", "2017"}
    assert "30" in ground.numbers_in("within thirty days") and "15" in ground.numbers_in("the 15th")


def test_bad_layout_fails():
    e = errors(lambda s: s["scenes"][1].update(layout="spiral"))
    assert any("layout must be" in x for x in e)


def test_flow_warns_about_order():
    src, scr = load()
    scr["scenes"][1]["layout"] = "flow"
    rep = ground.validate(scr, src)
    assert rep.ok and any("flow" in w for w in rep.warnings)

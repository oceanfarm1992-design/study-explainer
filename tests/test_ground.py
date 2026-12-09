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


def _eq_script(op2="-", text="Taxable income is assessable income after deducting losses."):
    src = {"file": "n.txt", "units": [{"id": "S1", "locator": "block 1", "text": text}]}
    pt = lambda head, op, ev: {"head": head, "op": op, "narration": head + ".", "cites": ["S1"], "evidence": [ev]}
    scr = {"scenes": [{"tag": "T", "title": "Taxable income", "layout": "equation", "points": [
        pt("Taxable income", "", "Taxable income"), pt("Assessable income", "=", "assessable income"),
        pt("Losses", op2, "after deducting losses")]}]}
    return scr, src


def test_equation_with_supported_operator_passes():
    scr, src = _eq_script()
    assert ground.validate(scr, src).ok


def test_equation_operator_needs_wording_in_notes():
    scr, src = _eq_script(op2="+")
    assert any("operator '+'" in e for e in ground.validate(scr, src).errors)
    scr, src = _eq_script(op2="-", text="Taxable income is assessable income and losses.")
    assert any("operator '-'" in e for e in ground.validate(scr, src).errors)


def test_equation_first_term_has_no_operator():
    scr, src = _eq_script()
    scr["scenes"][0]["points"][0]["op"] = "="
    assert any("first term" in e for e in ground.validate(scr, src).errors)


def test_tree_needs_branches():
    src = {"file": "n.txt", "units": [{"id": "S1", "locator": "b", "text": "Income has four sources."}]}
    scr = {"scenes": [{"title": "Income", "layout": "tree", "points": [
        {"head": "Income", "narration": "Income.", "cites": ["S1"], "evidence": ["Income has"]}]}]}
    assert any("tree" in e for e in ground.validate(scr, src).errors)

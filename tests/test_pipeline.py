"""Tests du pipeline complet, sans réseau (faux dataset + faux juge)."""
import json
import shutil
from pathlib import Path

import pytest

from llmjudge import data, metrics as M
from llmjudge.clients import JudgeConfig, make_client
from llmjudge.engine import judge_one, run_judge, read_judgments
from llmjudge.parsing import parse_judgment, position_to_canonical
from llmjudge.prompts import load_prompt, render, list_prompts

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "tests" / "_tmp"


# ---------------------------------------------------------------- parsing
@pytest.mark.parametrize("text,winner,status", [
    ('{"reasoning": "x", "winner": "A", "confidence": 4}', "A", "json_ok"),
    ('```json\n{"reasoning": "x", "winner": "B"}\n```', "B", "json_ok"),
    ('Sure! Here is my verdict: {"reasoning": "a {nested} brace", "winner": "tie"} done', "tie", "json_extracted"),
    ('{"winner": "Assistant A"}', "A", "json_ok"),
    ('Explanation... [[B]]', "B", "regex_fallback"),
    ('{"reasoning": "unterminated, "winner": "C"', "tie", "regex_fallback"),
    ('I cannot decide.', None, "failed"),
])
def test_parse(text, winner, status):
    r = parse_judgment(text)
    assert r["winner"] == winner and r["parse_status"] == status


def test_position_mapping():
    assert position_to_canonical("A", "AB") == "1"
    assert position_to_canonical("A", "BA") == "2"
    assert position_to_canonical("B", "BA") == "1"
    assert position_to_canonical("tie", "BA") == "tie"


# ---------------------------------------------------------------- données
def test_canonical_vote_flips_when_models_swapped():
    assert data.canonical_vote("gpt-4", "alpaca-13b", "model_a")[:3] == ("alpaca-13b", "gpt-4", "2")
    assert data.canonical_vote("alpaca-13b", "gpt-4", "model_a")[:3] == ("alpaca-13b", "gpt-4", "1")
    assert data.canonical_vote("b", "a", "tie (inconsistent)")[2] == "tie"


def test_majority():
    assert data.majority(["1", "1", "2"]) == "1"
    assert data.majority(["1", "2"]) == "tie"
    assert data.majority([]) is None


@pytest.fixture(scope="module")
def sample():
    import sys
    sys.path.insert(0, str(ROOT / "tests"))
    from make_fixture import make
    shutil.rmtree(TMP, ignore_errors=True)
    raw = make(TMP / "raw", seed=1, n_rows=300)
    path = data.prepare(n_items=40, raw_dir=raw, out_dir=TMP / "processed", download=False)
    return data.load_sample(path)


def test_sample_is_stratified_and_prefix_balanced(sample):
    cats = [it["category"] for it in sample[:16]]
    assert len(set(cats)) == 8  # les 16 premiers couvrent les 8 catégories


def test_render_swaps_answers(sample):
    tpl = load_prompt("mtbench")
    it = sample[0]
    _, u_ab = render(tpl, it, "AB")
    _, u_ba = render(tpl, it, "BA")
    a1 = it["answers_1"][0][:30]
    assert u_ab.index(a1) < u_ab.index(it["answers_2"][0][:30])
    assert u_ba.index(a1) > u_ba.index(it["answers_2"][0][:30])
    assert "{{" not in u_ab


def test_all_prompts_render(sample):
    for pid in list_prompts():
        s, u = render(load_prompt(pid), sample[1], "BA")
        assert "{{" not in s + u and "winner" in (s + u)


# ---------------------------------------------------------------- moteur + métriques
def test_end_to_end_with_mock(sample):
    out = run_judge(sample, "mock", "mtbench", results_dir=TMP / "results")
    n1 = sum(1 for _ in open(out))
    assert n1 == 2 * len(sample)
    run_judge(sample, "mock", "mtbench", results_dir=TMP / "results")  # reprise : rien à refaire
    assert sum(1 for _ in open(out)) == n1

    items = {it["item_id"]: it for it in sample}
    j = read_judgments(TMP / "results")
    comb = M.combine_orders(j, items)
    assert len(comb) == len(sample)
    summ = M.summary_table(comb, j)
    row = summ.iloc[0]
    assert 0 <= row["agree_S2"] <= 1 and 0 <= row["consistency"] <= 1
    assert row["parse_fail_rate"] == 0


def test_agreement_definitions():
    # S1 : égalités comptées ; S2 : égalités exclues
    assert M.agreement(["1"], [["1", "2", "tie"]], "S1") == pytest.approx(1 / 3)
    assert M.agreement(["1"], [["1", "2", "tie"]], "S2") == pytest.approx(1 / 2)
    assert M.agreement(["tie"], [["1"]], "S2") != M.agreement(["tie"], [["1"]], "S2")  # NaN

from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from claimledger.graphs.features import PRODUCTION
from evals.manifest import Dimension
from evals.run import ARMS
from evals.suite import DATASET, load_suite

pytestmark = pytest.mark.m5


def test_locked_distribution_and_operational_cases() -> None:
    cases = load_suite()
    assert len(cases) == 50
    assert Counter(item.dimension for item in cases) == {dimension: 10 for dimension in Dimension}
    assert Counter(item.split for item in cases) == {"development": 30, "holdout": 20}
    assert len({item.case_id for item in cases}) == len(cases)
    assert Counter(item.workflow for item in cases) == {
        "none": 40,
        "recall_diff": 4,
        "freeze_cas": 3,
        "partial_resume": 3,
    }


def test_changed_split_rejects_the_locked_file(tmp_path: Path) -> None:
    copy = tmp_path / DATASET.name
    copy.write_bytes(DATASET.read_bytes().replace(b'"development"', b'"holdout"', 1))
    copy.with_suffix(".sha256").write_bytes(DATASET.with_suffix(".sha256").read_bytes())
    with pytest.raises(ValueError, match="locked sample set or split"):
        load_suite(copy)


def test_exp_four_changes_only_text_thinking() -> None:
    reference, adaptive = (arm for arm in ARMS if arm.experiment == "Exp-4")
    assert reference.features.thinking == "all"
    assert adaptive.features == PRODUCTION
    assert replace(reference.features, thinking="dynamic") == adaptive.features
    assert reference.features.text_mode() == "reasoning"
    assert adaptive.features.text_mode() == "fast"
    assert adaptive.features.text_mode(conflict=True) == "reasoning"

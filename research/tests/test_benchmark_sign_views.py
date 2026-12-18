import numpy as np
import pytest

from scripts.field_testing.benchmark_sign_views import classify, confidence, summarize


def test_easy_clip_does_not_infer_two_more_views():
    calls = []

    def run(batch):
        calls.append(len(batch))
        return batch

    views = np.array([[30.0, 0.0], [0.0, 1.0], [0.0, 2.0]])
    assert classify(run, views, 0.65, 0.95)[2] == 1
    assert calls == [1]
    assert classify(run, views, 0.65, None)[2] == 3
    assert calls == [1, 3]


def test_uncertain_clip_reuses_original_and_keeps_full_result():
    views = np.array([[1.0, 0.9], [0.0, 1.5], [0.1, 3.0]], dtype=np.float32)
    calls = []

    def run(batch):
        calls.append(len(batch))
        return batch

    adaptive = classify(run, views, 0.65, 0.95)
    assert calls == [1, 2]
    assert adaptive == classify(run, views, 0.65, None)
    assert adaptive[0][0] == 1
    assert classify(run, views[:1], 0.65, 0.95)[2] == 1


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf")])
def test_invalid_calibration_is_not_a_fast_path(value):
    with pytest.raises(ValueError):
        confidence(np.array([1, 0]), value)
    with pytest.raises(ValueError):
        classify(lambda x: x, np.ones((3, 2)), 1, value)


def test_nonfinite_model_output_and_empty_data_fail():
    with pytest.raises(ValueError):
        classify(lambda x: x * np.nan, np.ones((3, 2)), 1, 0.95)
    with pytest.raises(ValueError):
        summarize([])


def test_report_counts_early_errors_and_rejection_changes_separately():
    row = {
        "target": 1,
        "full": dict(ids=[1, 0], views=3, ms=12.0, rejected=True),
        "adaptive": dict(ids=[0, 1], views=1, ms=8.0, rejected=False),
    }
    result = summarize([row])
    assert result["adaptive"]["top1_hits"] == 0
    assert result["adaptive"]["top5_hits"] == 1
    assert result["changed_top1"] == result["changed_rejection"] == 1
    assert result["wrong_early"] == result["early_exits"] == 1

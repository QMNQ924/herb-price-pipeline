"""Statistical conventions of the local API study."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

spec = spec_from_file_location("bench_summary", Path(__file__).parents[1]/"scripts/summarize_local_api.py")
summary = module_from_spec(spec)
spec.loader.exec_module(summary)


def test_start_cohort_and_completion_window_are_distinct():
    def req(a, b, state="ok"):
        return dict(start_s=a, end_s=b, status=state, ms=(b-a)*1000)

    rows = [req(-1, .1), req(0, .5), req(.1, 10.1, "timeout"), req(1, 1.1)]
    result = summary.stats(rows, 0, 1)
    assert result["n"] == result["finished"] == 2
    assert result["ok"] == 1
    assert result["goodput"] == result["rps"] == 2
    assert result["error_pct"] == 50
    assert result["p95"] == 10000
    assert result["ok_p95"] == 500


def test_empty_or_failed_sample_has_no_success_latency():
    assert summary.stats([], 0, 1)["error_pct"] is None
    rows = [dict(start_s=0, end_s=.1, status="schema", ms=100)]
    result = summary.stats(rows, 0, 1)
    assert result["timeouts"] == 0 and result["errors"] == 1
    assert result["ok_p95"] is None
    assert result["goodput"] == 0


def test_nearest_rank():
    assert summary.percentile(list(reversed(range(1,101))), .95) == 95

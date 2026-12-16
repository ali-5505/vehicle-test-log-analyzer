"""
Unit tests: each check gets a tiny hand-built log with exactly one problem,
and must catch it. A clean log must produce zero findings.
"""
import numpy as np
import pandas as pd

from analyzer.checks import (check_dropouts, check_missing_messages, check_ranges,
                             check_spikes, check_stuck, overall_verdict, run_all_checks)
from analyzer.decode import DecodedLog

SPEC = {
    "messages": {"ENGINE_DATA": {"period_ms": 10}},
    "signals": {"EngineRPM": {"min": 600, "max": 7000, "max_jump": 500, "stuck_window_s": 1}},
    "dropout_factor": 3,
    "rate_window_s": 1,
    "rate_tolerance": 0.5,
}


def make_log(times, values):
    frames = pd.DataFrame({"time": times, "message": "ENGINE_DATA", "frame_id": 256})
    signals = pd.DataFrame({"time": times, "message": "ENGINE_DATA",
                            "signal": "EngineRPM", "value": values})
    return DecodedLog(frames=frames, signals=signals, unknown_ids={})


def healthy(n=500):
    t = np.arange(n) * 0.01
    v = 2000 + 50 * np.sin(t * 3)
    return t, v


def test_clean_log_passes():
    t, v = healthy()
    findings = run_all_checks(make_log(t, v), SPEC)
    assert findings == []
    assert overall_verdict(findings) == "PASS"


def test_missing_message():
    empty = DecodedLog(pd.DataFrame(columns=["time", "message", "frame_id"]),
                       pd.DataFrame(columns=["time", "message", "signal", "value"]), {})
    assert len(check_missing_messages(empty, SPEC)) == 1


def test_dropout_detected():
    t, v = healthy()
    keep = (t < 2.0) | (t > 2.5)
    findings = check_dropouts(make_log(t[keep], v[keep]), SPEC)
    assert len(findings) == 1
    assert findings[0].start_s < 2.0 and findings[0].end_s > 2.5


def test_out_of_range_detected():
    t, v = healthy()
    v[100:110] = 8000
    findings = check_ranges(make_log(t, v), SPEC)
    assert len(findings) == 1
    assert "8000" in findings[0].detail


def test_single_frame_spike_is_one_finding():
    t, v = healthy()
    v[250] = 5000
    findings = check_spikes(make_log(t, v), SPEC)
    # The jump up and the jump back down are one event, not two
    assert len(findings) == 1


def test_stuck_signal_detected():
    t, v = healthy()
    v[100:300] = 1750.0
    findings = check_stuck(make_log(t, v), SPEC)
    assert len(findings) == 1
    assert "1750" in findings[0].detail


def test_short_flat_spot_is_not_stuck():
    t, v = healthy()
    v[100:150] = 1750.0
    assert check_stuck(make_log(t, v), SPEC) == []

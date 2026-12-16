"""
Data quality checks run on a decoded log.

Each check answers one question a test engineer asks before trusting a log:
  missing_message : did every module we expect actually show up?
  dropout         : did a message go silent partway through?
  rate            : is each message arriving at the speed it should?
  out_of_range    : did any signal report an impossible value?
  spike           : did any signal jump further than physics allows?
  stuck           : did a sensor freeze on one value?
  unknown_id      : are there frames the DBC can't explain?
"""
import json
from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

FAIL = "FAIL"
WARN = "WARN"


@dataclass
class Finding:
    check: str
    severity: str
    target: str
    start_s: float
    end_s: float
    detail: str

    def to_dict(self):
        return asdict(self)


def load_spec(path):
    with open(path) as f:
        return json.load(f)


def group_into_events(times, max_gap):
    """
    Turns a list of flagged timestamps into (start, end) events.
    Flags closer together than max_gap count as one event, so a 2 s problem
    shows up as 1 finding instead of 200.
    """
    times = np.sort(np.asarray(times))
    if len(times) == 0:
        return []
    events = []
    start = prev = times[0]
    for t in times[1:]:
        if t - prev > max_gap:
            events.append((start, prev))
            start = t
        prev = t
    events.append((start, prev))
    return events


def check_missing_messages(log, spec):
    seen = set(log.frames["message"]) if not log.frames.empty else set()
    findings = []
    for name in spec["messages"]:
        if name not in seen:
            findings.append(Finding("missing_message", FAIL, name, 0.0, 0.0,
                                    "Expected message never appeared in the log"))
    return findings


def check_dropouts(log, spec):
    findings = []
    factor = spec["dropout_factor"]
    for name, cfg in spec["messages"].items():
        times = log.frames.loc[log.frames["message"] == name, "time"].to_numpy()
        if len(times) < 2:
            continue
        period = cfg["period_ms"] / 1000
        gaps = np.diff(times)
        for i in np.where(gaps > factor * period)[0]:
            findings.append(Finding(
                "dropout", FAIL, name, float(times[i]), float(times[i + 1]),
                f"No frames for {gaps[i]:.2f} s (expected one every {cfg['period_ms']} ms)"))
    return findings


def check_rates(log, spec):
    """
    Splits the log into windows and checks the typical gap between frames in each.
    Uses the median gap so one dropout doesn't look like a rate problem.
    """
    findings = []
    window = spec["rate_window_s"]
    tolerance = spec["rate_tolerance"]
    for name, cfg in spec["messages"].items():
        times = log.frames.loc[log.frames["message"] == name, "time"].to_numpy()
        if len(times) < 3:
            continue
        expected = cfg["period_ms"] / 1000
        bad_windows = []
        bad_medians = []
        for w_start in np.arange(0, times[-1], window):
            in_window = times[(times >= w_start) & (times < w_start + window)]
            if len(in_window) < 3:
                continue
            median_gap = np.median(np.diff(in_window))
            if abs(median_gap - expected) / expected > tolerance:
                bad_windows.append(w_start)
                bad_medians.append(median_gap)
        for start, end in group_into_events(bad_windows, window * 1.5):
            actual_ms = np.median(bad_medians) * 1000
            findings.append(Finding(
                "rate", WARN, name, float(start), float(min(end + window, times[-1])),
                f"Arriving every ~{actual_ms:.0f} ms instead of {cfg['period_ms']} ms"))
    return findings


def _signal_series(log, signal):
    rows = log.signals[log.signals["signal"] == signal]
    return rows["time"].to_numpy(), rows["value"].to_numpy(), rows["message"].iloc[0] if len(rows) else None


def check_ranges(log, spec):
    findings = []
    for signal, cfg in spec["signals"].items():
        t, v, msg = _signal_series(log, signal)
        if msg is None:
            continue
        period = spec["messages"][msg]["period_ms"] / 1000
        bad = (v < cfg["min"]) | (v > cfg["max"])
        for start, end in group_into_events(t[bad], 3 * period):
            in_event = v[(t >= start) & (t <= end)]
            worst = in_event.max() if in_event.max() > cfg["max"] else in_event.min()
            findings.append(Finding(
                "out_of_range", FAIL, signal, float(start), float(end),
                f"Value {worst:g} outside allowed {cfg['min']} to {cfg['max']}"))
    return findings


def check_spikes(log, spec):
    findings = []
    for signal, cfg in spec["signals"].items():
        if cfg.get("max_jump") is None:
            continue
        t, v, msg = _signal_series(log, signal)
        if msg is None or len(v) < 2:
            continue
        period = spec["messages"][msg]["period_ms"] / 1000
        jumps = np.abs(np.diff(v))
        bad_times = t[1:][jumps > cfg["max_jump"]]
        for start, end in group_into_events(bad_times, 3 * period):
            in_event = jumps[(t[1:] >= start) & (t[1:] <= end)]
            findings.append(Finding(
                "spike", FAIL, signal, float(start), float(end),
                f"Jumped {in_event.max():g} in one frame (limit {cfg['max_jump']})"))
    return findings


def check_stuck(log, spec):
    findings = []
    for signal, cfg in spec["signals"].items():
        window = cfg.get("stuck_window_s")
        if window is None:
            continue
        t, v, msg = _signal_series(log, signal)
        if msg is None or len(v) < 2:
            continue
        # Walk through the signal and measure every run of identical values
        run_start = 0
        for i in range(1, len(v) + 1):
            if i == len(v) or v[i] != v[run_start]:
                duration = t[i - 1] - t[run_start]
                if duration >= window:
                    findings.append(Finding(
                        "stuck", FAIL, signal, float(t[run_start]), float(t[i - 1]),
                        f"Frozen at {v[run_start]:g} for {duration:.1f} s (sensor or logger stuck)"))
                run_start = i
    return findings


def check_unknown_ids(log):
    return [
        Finding("unknown_id", WARN, hex(frame_id), 0.0, 0.0,
                f"{count} frames with an ID not in the DBC")
        for frame_id, count in log.unknown_ids.items()
    ]


def run_all_checks(log, spec):
    findings = []
    findings += check_missing_messages(log, spec)
    findings += check_dropouts(log, spec)
    findings += check_rates(log, spec)
    findings += check_ranges(log, spec)
    findings += check_spikes(log, spec)
    findings += check_stuck(log, spec)
    findings += check_unknown_ids(log)
    findings.sort(key=lambda f: (f.start_s, f.check))
    return findings


def overall_verdict(findings):
    if any(f.severity == FAIL for f in findings):
        return "FAIL"
    if findings:
        return "PASS WITH WARNINGS"
    return "PASS"


def message_coverage(log, spec):
    """How complete each message's data is: frames received vs frames expected."""
    duration = log.frames["time"].max() if not log.frames.empty else 0
    rows = []
    for name, cfg in spec["messages"].items():
        received = int((log.frames["message"] == name).sum()) if not log.frames.empty else 0
        expected = int(round(duration / (cfg["period_ms"] / 1000))) + 1 if duration else 0
        pct = 100 * received / expected if expected else 0
        rows.append({"message": name, "received": received, "expected": expected,
                     "completeness_pct": round(min(pct, 100), 1)})
    return pd.DataFrame(rows)

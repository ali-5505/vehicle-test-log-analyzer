"""
Builds a single self-contained HTML test report (plots embedded), plus a JSON
file of the same findings so other tools or a CI pipeline can read it.
"""
import base64
import io
import json
from datetime import datetime
from html import escape

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

VERDICT_COLORS = {"PASS": "#1a7f37", "PASS WITH WARNINGS": "#b7791f", "FAIL": "#c62828"}
SEVERITY_COLORS = {"FAIL": "#c62828", "WARN": "#b7791f"}


def _fig_to_base64(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def _signal_plot(log, signal, findings, spec):
    rows = log.signals[log.signals["signal"] == signal]
    fig, ax = plt.subplots(figsize=(10, 2.6))
    ax.plot(rows["time"], rows["value"], linewidth=0.8, color="#2b4c7e")
    cfg = spec["signals"].get(signal, {})
    # Dashed lines show the allowed range from the spec
    for limit in (cfg.get("min"), cfg.get("max")):
        if limit is not None:
            ax.axhline(limit, linestyle="--", linewidth=0.8, color="#888")
    # Shaded bands mark where each finding happened
    for f in findings:
        pad = 0.3
        ax.axvspan(f.start_s - pad, f.end_s + pad, color=SEVERITY_COLORS[f.severity], alpha=0.2)
    ax.set_title(signal, fontsize=10, loc="left")
    ax.set_xlabel("time (s)")
    ax.grid(alpha=0.3)
    return _fig_to_base64(fig)


def _message_timeline(log, spec, findings):
    # One row per message: every tick is a received frame, so gaps are visible at a glance
    names = list(spec["messages"])
    fig, ax = plt.subplots(figsize=(10, 0.5 * len(names) + 0.8))
    for i, name in enumerate(names):
        times = log.frames.loc[log.frames["message"] == name, "time"]
        ax.vlines(times, i - 0.35, i + 0.35, linewidth=0.3, color="#2b4c7e")
    for f in findings:
        if f.target in names and f.check in ("dropout", "rate"):
            i = names.index(f.target)
            ax.axvspan(f.start_s, f.end_s, ymin=(i) / len(names), ymax=(i + 1) / len(names),
                       color=SEVERITY_COLORS[f.severity], alpha=0.3)
    ax.set_yticks(range(len(names)))
    ax.set_yticklabels(names, fontsize=8)
    ax.set_ylim(-0.6, len(names) - 0.4)
    ax.set_xlabel("time (s)")
    ax.set_title("Frame arrival by message", fontsize=10, loc="left")
    return _fig_to_base64(fig)


def build_html(log_name, verdict, findings, coverage, log, spec):
    color = VERDICT_COLORS[verdict]
    duration = log.frames["time"].max() if not log.frames.empty else 0

    finding_rows = "".join(
        f"<tr><td style='color:{SEVERITY_COLORS[f.severity]};font-weight:600'>{f.severity}</td>"
        f"<td>{escape(f.check)}</td><td>{escape(f.target)}</td>"
        f"<td>{f.start_s:.2f} to {f.end_s:.2f} s</td><td>{escape(f.detail)}</td></tr>"
        for f in findings
    ) or "<tr><td colspan='5'>No issues found. Log is good to use.</td></tr>"

    coverage_rows = "".join(
        f"<tr><td>{r.message}</td><td>{r.received}</td><td>{r.expected}</td>"
        f"<td>{r.completeness_pct}%</td></tr>"
        for r in coverage.itertuples()
    )

    timeline = _message_timeline(log, spec, findings)
    flagged_signals = sorted({f.target for f in findings if f.target in spec["signals"]})
    signal_imgs = "".join(
        f"<img src='data:image/png;base64,"
        f"{_signal_plot(log, s, [f for f in findings if f.target == s], spec)}'>"
        for s in flagged_signals
    )

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Test Log Report: {escape(log_name)}</title>
<style>
body {{ font-family: -apple-system, Segoe UI, Arial, sans-serif; margin: 32px auto; max-width: 1000px; color: #222; }}
h1 {{ margin-bottom: 4px; }}
.verdict {{ display: inline-block; padding: 6px 16px; border-radius: 6px; color: white; background: {color}; font-weight: 700; font-size: 20px; }}
.meta {{ color: #666; margin: 8px 0 24px; }}
table {{ border-collapse: collapse; width: 100%; margin-bottom: 28px; font-size: 14px; }}
th, td {{ border-bottom: 1px solid #ddd; padding: 6px 8px; text-align: left; }}
th {{ background: #f4f6f8; }}
img {{ width: 100%; margin-bottom: 12px; }}
</style></head><body>
<h1>Vehicle Test Log Report</h1>
<div class="meta">Log: <b>{escape(log_name)}</b> &middot; Duration: {duration:.1f} s &middot;
Frames: {len(log.frames):,} &middot; Generated {datetime.now():%Y-%m-%d %H:%M}</div>
<div class="verdict">{verdict}</div>
<h2>Findings ({len(findings)})</h2>
<table><tr><th>Severity</th><th>Check</th><th>Target</th><th>When</th><th>Detail</th></tr>{finding_rows}</table>
<h2>Message completeness</h2>
<table><tr><th>Message</th><th>Received</th><th>Expected</th><th>Complete</th></tr>{coverage_rows}</table>
<h2>Timeline</h2>
<img src="data:image/png;base64,{timeline}">
{"<h2>Flagged signals</h2>" + signal_imgs if signal_imgs else ""}
</body></html>"""


def write_reports(out_dir, log_name, verdict, findings, coverage, log, spec):
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = log_name.rsplit(".", 1)[0]

    html_path = out_dir / f"{stem}_report.html"
    html_path.write_text(build_html(log_name, verdict, findings, coverage, log, spec))

    json_path = out_dir / f"{stem}_report.json"
    json_path.write_text(json.dumps({
        "log": log_name,
        "verdict": verdict,
        "findings": [f.to_dict() for f in findings],
        "coverage": coverage.to_dict(orient="records"),
    }, indent=2))

    return html_path, json_path

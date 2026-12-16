"""
Command line entry point.

  python -m analyzer sample_logs/faulty_drive.asc
  python -m analyzer my_log.asc --dbc dbc/test_vehicle.dbc --spec specs/test_vehicle_spec.json --out reports

Exit code is 0 on PASS / PASS WITH WARNINGS and 1 on FAIL, so a test lab
script or CI pipeline can stop automatically when a log is bad.
"""
import argparse
import sys
from pathlib import Path

from analyzer.checks import load_spec, message_coverage, overall_verdict, run_all_checks
from analyzer.decode import decode_log
from analyzer.report import write_reports


def main():
    parser = argparse.ArgumentParser(description="Check a vehicle CAN test log and write a report")
    parser.add_argument("logs", nargs="+", help="One or more log files (.asc, .log, .blf)")
    parser.add_argument("--dbc", default="dbc/test_vehicle.dbc")
    parser.add_argument("--spec", default="specs/test_vehicle_spec.json")
    parser.add_argument("--out", default="reports")
    args = parser.parse_args()

    spec = load_spec(args.spec)
    any_fail = False

    for log_path in map(Path, args.logs):
        log = decode_log(log_path, args.dbc)
        findings = run_all_checks(log, spec)
        verdict = overall_verdict(findings)
        coverage = message_coverage(log, spec)
        html_path, _ = write_reports(Path(args.out), log_path.name, verdict, findings, coverage, log, spec)

        print(f"{log_path.name}: {verdict} ({len(findings)} findings) -> {html_path}")
        for f in findings:
            print(f"  [{f.severity}] {f.check:<15} {f.target:<15} {f.start_s:7.2f}s  {f.detail}")
        any_fail = any_fail or verdict == "FAIL"

    sys.exit(1 if any_fail else 0)


if __name__ == "__main__":
    main()

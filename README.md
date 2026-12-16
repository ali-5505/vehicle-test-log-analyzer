# Vehicle Test Log Analyzer

Automated data quality checks for vehicle CAN bus test logs. Point it at a log from a test drive, dyno run or ADAS validation session and it tells you, in seconds, whether the data is usable and exactly where it isn't.

## The problem

A test vehicle comes back from a session with millions of CAN frames. Before anyone analyzes them, an engineer has to confirm the log is trustworthy: every module reported, nothing dropped out, no sensor froze, no garbage values. Done by hand in CANalyzer, that's slow, inconsistent, and easy to miss. A bad log that slips through wastes the test slot, the driver, and the vehicle time.

## What it does

```
.asc / .log / .blf log  ->  decode with DBC  ->  7 checks against a spec  ->  HTML + JSON report, exit code
```

| Check | Question it answers | Severity |
|---|---|---|
| missing_message | Did every expected module show up? | FAIL |
| dropout | Did a message go silent partway through? | FAIL |
| rate | Is each message arriving at its expected period? | WARN |
| out_of_range | Did a signal report an impossible value? | FAIL |
| spike | Did a signal jump further than physics allows in one frame? | FAIL |
| stuck | Did a sensor freeze on one value? | FAIL |
| unknown_id | Are there frames the DBC can't explain? | WARN |

Everything a "healthy" log looks like lives in one spec file (`specs/test_vehicle_spec.json`): message periods, signal limits, max jump per frame, stuck window. A new vehicle program means a new DBC and spec, not new code.

## Results

Ran against a 2-minute drive cycle (27,600 frames, 5 messages, 10 signals) with 5 injected faults:

| Injected fault | Caught as |
|---|---|
| Vehicle speed drops out for 2.5 s | dropout (FAIL) |
| Battery sags to 10.8 V for 1 s | out_of_range (FAIL) |
| One corrupted RPM frame reads 9000 | out_of_range + spike (FAIL) |
| RPM sensor frozen for 10 s | stuck (FAIL) |
| ADAS status slows from 50 ms to 100 ms | rate (WARN) |

**5 of 5 faults caught, 0 false alarms on the clean log.** Each event is reported once with start/end time, not once per bad frame.

## Run it

```bash
pip install -r requirements.txt
python -m analyzer.simulate                                     # builds sample_logs/clean_drive.asc and faulty_drive.asc
python -m analyzer sample_logs/clean_drive.asc sample_logs/faulty_drive.asc
python -m pytest                                                # 7 unit tests
```

Reports land in `reports/`. Exit code is 1 if any log FAILs, so a lab script or CI job can stop automatically on bad data.

## Project layout

```
analyzer/
  simulate.py   builds realistic sample logs (Vector ASC) with optional injected faults
  decode.py     raw CAN frames -> engineering values using the DBC
  checks.py     the 7 data quality checks
  report.py     HTML report with timeline + flagged signal plots, and JSON output
  __main__.py   command line entry point
dbc/            CAN database for the test vehicle
specs/          what a healthy log looks like
tests/          unit tests, one per check
```

## Note on data

Real OEM test logs are proprietary, so the sample logs are generated from the DBC with a realistic drive cycle (launch, highway cruise with ACC, braking, stop). The analyzer reads any standard log format python-can supports, so it runs unchanged on real logs.

## Next steps

- Run on public real-vehicle CAN data with an open-source DBC (opendbc)
- Cross-signal checks (e.g. brake pedal pressed but brake pressure flat)
- Flag frames arriving much faster than spec as possible CAN injection
- Batch mode summary across a full day of test runs

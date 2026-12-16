"""
Generates sample CAN logs in Vector ASC format (the format CANalyzer/CANoe save).

Real test vehicle logs are owned by OEMs and not public, so this builds a
realistic 2-minute drive cycle from the DBC: launch, highway cruise with ACC on,
braking, and a stop. It writes two logs:
  - clean_drive.asc  : healthy log, should PASS every check
  - faulty_drive.asc : same drive with 5 injected faults the analyzer must catch
"""
import argparse
import math
import random
from pathlib import Path

import can
import cantools

# How often each message is sent, in seconds (matches the DBC comments)
PERIODS = {
    "ENGINE_DATA": 0.010,
    "VEHICLE_SPEED": 0.020,
    "BRAKE_DATA": 0.020,
    "ADAS_STATUS": 0.050,
    "BATTERY_DATA": 0.100,
}

DURATION_S = 120.0


def speed_profile(t):
    # Target speed in km/h at time t: launch, cruise, slow down, cruise, stop
    if t < 5:
        return 0.0
    if t < 35:
        return (t - 5) / 30 * 100
    if t < 60:
        return 100.0
    if t < 65:
        return 100 - (t - 60) / 5 * 60
    if t < 105:
        return 40.0
    if t < 115:
        return 40 - (t - 105) / 10 * 40
    return 0.0


def vehicle_state(t, rng):
    # Builds every signal value for time t from the speed profile
    speed = speed_profile(t)
    accel = speed_profile(t + 0.5) - speed_profile(t)
    braking = accel < -0.5

    rpm = 750 + speed * 25 + 15 * math.sin(t * 2.0) + rng.gauss(0, 1)
    coolant = min(90, 60 + t * 0.5)
    throttle = max(0, min(100, 10 + accel * 40)) if not braking else 0
    brake_pressure = 30 + abs(accel) * 20 if braking else 0
    acc_active = 1 if speed > 60 else 0
    lead_distance = 60 + 20 * math.sin(t / 7) if acc_active else 0
    battery = 14.1 + rng.gauss(0, 0.02)

    return {
        "EngineRPM": rpm,
        "CoolantTemp": coolant,
        "ThrottlePos": throttle,
        "VehicleSpeed": speed,
        "BrakePressure": brake_pressure,
        "BrakePedal": 1 if braking else 0,
        "ACC_Active": acc_active,
        "FCW_Alert": 0,
        "LeadDistance": lead_distance,
        "BatteryVoltage": battery,
    }


def apply_faults(msg_name, t, values):
    """
    Injects the 5 faults into the faulty log.
    Returns None when the frame should be dropped (simulates lost data).
    """
    # Fault 1: VEHICLE_SPEED drops out for 2.5 s (loose connector / logger overload)
    if msg_name == "VEHICLE_SPEED" and 40.0 <= t < 42.5:
        return None
    # Fault 2: battery voltage sags below spec for 1 s
    if 55.0 <= t < 56.0:
        values["BatteryVoltage"] = 10.8
    # Fault 3: one corrupted RPM frame spikes to 9000
    if msg_name == "ENGINE_DATA" and abs(t - 80.0) < 0.005:
        values["EngineRPM"] = 9000
    # Fault 4: RPM sensor freezes at one value for 10 s (stuck signal)
    if 92.0 <= t < 102.0:
        values["EngineRPM"] = 1750.0
    # Fault 5: ADAS_STATUS slows from 50 ms to 100 ms for the last 20 s (rate problem)
    if msg_name == "ADAS_STATUS" and t >= 100.0 and round(t / 0.05) % 2 != 0:
        return None
    return values


def build_frames(db, faulty, seed=7):
    # Builds every frame for the whole drive, sorted by time
    rng = random.Random(seed)
    frames = []
    for msg_name, period in PERIODS.items():
        msg_def = db.get_message_by_name(msg_name)
        n = int(DURATION_S / period)
        for i in range(n):
            t = round(i * period, 6)
            values = vehicle_state(t, rng)
            if faulty:
                values = apply_faults(msg_name, t, values)
                if values is None:
                    continue
            signal_values = {s.name: values[s.name] for s in msg_def.signals}
            data = msg_def.encode(signal_values, strict=False)
            frames.append(can.Message(
                timestamp=t,
                arbitration_id=msg_def.frame_id,
                data=data,
                is_extended_id=False,
                channel=1,
            ))
    frames.sort(key=lambda m: m.timestamp)
    return frames


def write_asc(frames, path):
    with can.ASCWriter(str(path)) as writer:
        for frame in frames:
            writer.on_message_received(frame)


def main():
    parser = argparse.ArgumentParser(description="Generate sample CAN logs")
    parser.add_argument("--dbc", default="dbc/test_vehicle.dbc")
    parser.add_argument("--out", default="sample_logs")
    args = parser.parse_args()

    db = cantools.database.load_file(args.dbc)
    out = Path(args.out)
    out.mkdir(exist_ok=True)

    write_asc(build_frames(db, faulty=False), out / "clean_drive.asc")
    write_asc(build_frames(db, faulty=True), out / "faulty_drive.asc")
    print(f"Wrote {out / 'clean_drive.asc'} and {out / 'faulty_drive.asc'}")


if __name__ == "__main__":
    main()

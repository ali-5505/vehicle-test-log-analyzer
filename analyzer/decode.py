"""
Reads a CAN log (Vector .asc, candump .log, .blf, .csv) and decodes raw frames
into real signals using a DBC file.

Raw CAN frame:   ID 0x100, data 0B 2E 32 ...   (just bytes)
After decoding:  EngineRPM = 2850.75 rpm, CoolantTemp = 90 degC, ...
"""
from dataclasses import dataclass

import can
import cantools
import pandas as pd


@dataclass
class DecodedLog:
    # One row per received frame: time, message name, frame ID
    frames: pd.DataFrame
    # One row per signal value: time, message, signal, value
    signals: pd.DataFrame
    # Frame IDs in the log that the DBC does not know about
    unknown_ids: dict


def decode_log(log_path, dbc_path):
    db = cantools.database.load_file(dbc_path)
    frame_rows = []
    signal_rows = []
    unknown_ids = {}

    for msg in can.LogReader(str(log_path)):
        # Skip error frames and remote frames, they carry no signal data
        if msg.is_error_frame or msg.is_remote_frame:
            continue
        try:
            msg_def = db.get_message_by_frame_id(msg.arbitration_id)
        except KeyError:
            unknown_ids[msg.arbitration_id] = unknown_ids.get(msg.arbitration_id, 0) + 1
            continue

        frame_rows.append({
            "time": msg.timestamp,
            "message": msg_def.name,
            "frame_id": msg.arbitration_id,
        })
        decoded = msg_def.decode(msg.data, decode_choices=False)
        for signal_name, value in decoded.items():
            signal_rows.append({
                "time": msg.timestamp,
                "message": msg_def.name,
                "signal": signal_name,
                "value": float(value),
            })

    frames = pd.DataFrame(frame_rows)
    signals = pd.DataFrame(signal_rows)

    # Make time start at 0 so reports read "12.4 s into the test"
    if not frames.empty:
        t0 = frames["time"].min()
        frames["time"] -= t0
        signals["time"] -= t0

    return DecodedLog(frames=frames, signals=signals, unknown_ids=unknown_ids)

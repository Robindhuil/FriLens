"""Turn the GoPro video of a mapping pass into a pass folder frilens_map.py builds a map from.

The phone gives the poses (poses.csv: ARCore, every frame), the GoPro the pictures. The clocks
meet through rotation: the size of the GoPro's gyro rate against the phone's rotation rate, which
does not depend on how the GoPro sits on the holder. docs/2026-12-13-navrh-gopro.md

    py tools\\mapping\\frilens_gopro.py <...\\frilens-…-mapN>    →  frilens-…-mapN-gopro\\
    py tools\\mapping\\frilens_gopro.py --selftest
"""
import argparse
import csv
import json
import math
import struct
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from gopro import chapter_key

HZ = 100.0              # the grid both rotation rates are resampled to
SMOOTH_S = 0.1          # box filter: the phone's poses come at 25–30 Hz, the gyro at 200
SEARCH_S = 5.0          # around the time the monitor saw the GoPro start
EDGE_S = 30.0           # the wiggles at the start and at the end
MAX_GAP_S = 0.2
MIN_CORRELATION = 0.8   # to be checked on the one-minute test
MAX_DRIFT = 200e-6
STEP_M, STEP_DEG = 0.30, 10.0   # the same trigger as MappingCapture
PICK_S = 0.3            # the sharpest frame this long after the trigger
FRAMES_HEADER = "idx,time_s,file,tracking,px,py,pz,qx,qy,qz,qw,fx,fy,cx,cy,w,h,ang_speed_dps"
GPMF_TYPES = {"b": "b", "B": "B", "s": "h", "S": "H", "l": "i", "L": "I", "f": "f", "d": "d"}


def gpmf_gyro(payload):
    """Gyro samples (rad/s, n × 3) of one GPMF payload: GYRO divided by the SCAL of its stream."""
    out = []

    def walk(buf, scale):
        i = 0
        while i + 8 <= len(buf):
            key, typ, size = buf[i:i + 4], chr(buf[i + 4]), buf[i + 5]
            n = size * struct.unpack(">H", buf[i + 6:i + 8])[0]
            data = buf[i + 8:i + 8 + n]
            i += 8 + ((n + 3) & ~3)
            if typ == "\0":
                walk(data, [1.0])  # nested; every STRM has its own SCAL
            elif key == b"SCAL" and typ in GPMF_TYPES:
                c = GPMF_TYPES[typ]
                scale[:] = struct.unpack(f">{n // struct.calcsize(c)}{c}", data)
            elif key == b"GYRO" and typ == "s":
                out.append(np.frombuffer(data, ">i2").reshape(-1, 3) / np.asarray(scale, float))

    walk(payload, [1.0])
    return np.concatenate(out) if out else np.zeros((0, 3))


def probe(path, *args):
    return json.loads(subprocess.run(["ffprobe", "-v", "error", "-of", "json", *args, str(path)],
                                     capture_output=True, text=True, check=True).stdout)


def video_gyro(chapters):
    """(video time, |gyro| rad/s) over all chapters back to back, and each chapter's start time."""
    times, rates, starts, offset = [], [], [], 0.0
    for path in chapters:
        streams = probe(path, "-show_streams")["streams"]
        gpmd = next(s["index"] for s in streams if s.get("codec_tag_string") == "gpmd")
        video = next(s for s in streams if s["codec_type"] == "video")
        packets = probe(path, "-select_streams", str(gpmd), "-show_packets")["packets"]
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", f"0:{gpmd}", "-c", "copy",
                              "-f", "data", "-"], capture_output=True, check=True).stdout
        at = 0
        for packet in packets:
            size = int(packet["size"])
            gyro = gpmf_gyro(raw[at:at + size])
            at += size
            if len(gyro):
                start, length = float(packet["pts_time"]), float(packet["duration_time"])
                times.append(offset + start + length * (np.arange(len(gyro)) + 0.5) / len(gyro))
                rates.append(np.linalg.norm(gyro, axis=1))
        if at != len(raw):
            raise ValueError(f"{path.name}: pakety GPMF ({at} B) nesedia s prúdom ({len(raw)} B)")
        starts.append(offset)
        offset += float(video["duration"])
    return np.concatenate(times), np.concatenate(rates), starts


def read_poses(path):
    """(time, tracking, position n × 3, rotation n × 4 xyzw) from poses.csv."""
    with open(path, encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    t = np.array([float(r["time_s"]) for r in rows])
    ok = np.array([r["tracking"] == "1" for r in rows])
    p = np.array([[float(r[k]) for k in ("px", "py", "pz")] for r in rows])
    q = np.array([[float(r[k]) for k in ("qx", "qy", "qz", "qw")] for r in rows])
    return t, ok, p, q


def phone_rate(t, ok, q):
    """(time, rotation rate rad/s) between neighbouring tracked poses at most MAX_GAP_S apart."""
    dt = np.diff(t)
    good = ok[1:] & ok[:-1] & (dt > 0) & (dt <= MAX_GAP_S)
    angle = 2 * np.arccos(np.abs(np.sum(q[1:] * q[:-1], axis=1)).clip(0, 1))
    return ((t[1:] + t[:-1]) / 2)[good], (angle / np.where(dt > 0, dt, 1))[good]


# --- selftest ------------------------------------------------------------------------


def klv(key, typ, size, repeat, data):
    return key + bytes([ord(typ), size]) + struct.pack(">H", repeat) + data + b"\0" * ((-len(data)) % 4)


def check_gpmf(check):
    gyro = klv(b"SCAL", "s", 2, 1, struct.pack(">h", 10)) + klv(b"GYRO", "s", 6, 2, struct.pack(">6h", 10, 0, 0, 0, 20, 0))
    accl = klv(b"SCAL", "s", 2, 1, struct.pack(">h", 1)) + klv(b"ACCL", "s", 6, 1, struct.pack(">3h", 9, 9, 9))
    streams = klv(b"STRM", "\0", 1, len(gyro), gyro) + klv(b"STRM", "\0", 1, len(accl), accl)
    found = gpmf_gyro(klv(b"DEVC", "\0", 1, len(streams), streams))
    check("gpmf: dve vzorky gyroskopu delené SCAL svojho prúdu",
          found.shape == (2, 3) and np.allclose(found, [[1, 0, 0], [0, 2, 0]]))


def check_phone_rate(check):
    t = np.arange(0, 2, 1 / 30)
    q = np.array([[0.0, math.sin(0.25 * x), 0.0, math.cos(0.25 * x)] for x in t])  # 0.5 rad/s about Y
    ok = np.ones(len(t), bool)
    ok[30] = False
    _, rate = phone_rate(t, ok, q)
    check("telefón: 0,5 rad/s, páry so stratou vynechané", len(rate) == len(t) - 3 and np.allclose(rate, 0.5, atol=1e-6))


SELFTESTS = [check_gpmf, check_phone_rate]


def selftest():
    results = []

    def check(name, ok):
        results.append((name, bool(ok)))

    for test in SELFTESTS:
        try:
            test(check)
        except Exception as error:  # a crash in one group must not hide the others
            results.append((f"{test.__name__} spadol: {error!r}", False))
    for name, ok in results:
        print(f"{'ok   ' if ok else 'CHYBA'}  {name}")
    failed = sum(1 for _, ok in results if not ok)
    print(f"{len(results) - failed}/{len(results)} kontrol prešlo")
    return 1 if failed else 0


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Video GoPro z mapovacieho prechodu → priečinok snímok pre frilens_map.py.")
    parser.add_argument("folder", nargs="?", help="priečinok prechodu z telefónu (s podpriečinkom gopro)")
    parser.add_argument("--selftest", action="store_true", help="overí logiku bez videa")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.folder:
        parser.print_help()
        return 1
    return convert(Path(args.folder))


if __name__ == "__main__":
    sys.exit(main())

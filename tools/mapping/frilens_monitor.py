#!/usr/bin/env python3
"""Live monitor of a FriLens mapping pass, drawn in Rerun.

    python tools/mapping/frilens_monitor.py live
    python tools/mapping/frilens_monitor.py replay C:/.../frilens-20261003-134724.csv
    python tools/mapping/frilens_monitor.py demo
    python tools/mapping/frilens_monitor.py --selftest

live listens on 127.0.0.1:47800, keeps `adb reverse` set up so the phone reaches it over
the cable, and draws what FriLens sends (protocol.py). replay draws an old session log.
demo pretends to be a phone, to try live without one.
"""
from __future__ import annotations

import argparse
import glob
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

import cv2
import numpy as np
import rerun as rr
import rerun.blueprint as rrb

sys.path.insert(1, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # after tools/mapping
from frilens_eval import jump_events, read_log  # noqa: E402  (tools/frilens_eval.py)
from protocol import PORT, Reader, encode  # noqa: E402
from view_coverage import COLORS, Coverage  # noqa: E402


# --- orientation -------------------------------------------------------------------


def quat_mul(a, b):
    """Hamilton product of two (x, y, z, w) quaternions."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def euler_to_quat(yaw_deg, pitch_deg, roll_deg):
    """Unity's Quaternion.Euler(pitch, yaw, roll): about Z, then X, then Y."""
    def about(axis, degrees):
        half = math.radians(degrees) / 2
        v = [0.0, 0.0, 0.0]
        v[axis] = math.sin(half)
        return (v[0], v[1], v[2], math.cos(half))

    return quat_mul(quat_mul(about(1, yaw_deg), about(0, pitch_deg)), about(2, roll_deg))


def forward(q):
    """Where the camera looks: q applied to Unity's +Z."""
    x, y, z, w = q
    return (2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y))


# --- warnings ----------------------------------------------------------------------


class Alerts:
    """Turns the stream into warnings. Pure: times come in, (level, text) pairs go out."""

    def __init__(self, jump_m=0.3, jump_dt_s=0.25, spin_dps=60.0, spin_s=1.0,
                 blur=50.0, blur_every_s=3.0, silence_s=2.0):
        self.jump_m, self.jump_dt_s = jump_m, jump_dt_s
        self.spin_dps, self.spin_s = spin_dps, spin_s
        self.blur, self.blur_every_s = blur, blur_every_s
        self.silence_s = silence_s
        self._last = None        # (time, position) of the previous pose
        self._tracking = None    # None until the first pose
        self._lost_at = None
        self._spin_since = None
        self._spin_warned = False
        self._blur_at = -1e9
        self._silent = False

    def pose(self, t, p, tracking, reason="", ang_dps=0.0):
        out = []
        ok = tracking == "Tracking"
        if self._tracking is True and not ok:
            out.append(("ERROR", f"strata sledovania ({reason or tracking})"))
            self._lost_at = t
        elif self._tracking is False and ok:
            gone = f" po {t - self._lost_at:.1f} s" if self._lost_at is not None else ""
            out.append(("INFO", f"sledovanie beží{gone}"))
        self._tracking = ok

        if ok and self._last is not None:
            dt = t - self._last[0]
            moved = math.dist(p, self._last[1])
            if 0 < dt <= self.jump_dt_s and moved > self.jump_m:
                out.append(("WARN", f"skok {moved:.2f} m za {dt:.2f} s"))
        self._last = (t, p)

        if ang_dps > self.spin_dps:
            if self._spin_since is None:
                self._spin_since = t
            if not self._spin_warned and t - self._spin_since >= self.spin_s:
                out.append(("WARN", f"rýchle otáčanie {ang_dps:.0f}°/s, snímky sa odkladajú"))
                self._spin_warned = True
        else:
            self._spin_since = None
            self._spin_warned = False
        return out

    def sharpness(self, t, value):
        if value < self.blur and t - self._blur_at >= self.blur_every_s:
            self._blur_at = t
            return [("WARN", f"rozmazané, ostrosť {value:.0f} pod prahom {self.blur:.0f}")]
        return []

    def silence(self, seconds):
        if seconds >= self.silence_s and not self._silent:
            self._silent = True
            return [("WARN", f"kábel: {seconds:.0f} s bez dát")]
        if seconds < self.silence_s and self._silent:
            self._silent = False
            return [("INFO", "dáta znova tečú")]
        return []


# --- selftest ----------------------------------------------------------------------


def check_protocol(check):
    first = encode({"t": "img", "time": 1.5}, b"\x00\x01\n\x02")
    second = encode({"t": "pose", "time": 2.0})
    reader = Reader()
    got = []
    for byte in first + second:  # TCP may cut anywhere, so feed one byte at a time
        got += reader.feed(bytes([byte]))
    check("protokol: dve správy po bajtoch", len(got) == 2)
    check("protokol: dĺžka dát v hlavičke", got[0][0].get("n") == 4)
    check("protokol: dáta s \\n prežijú", got[0][1] == b"\x00\x01\n\x02")
    check("protokol: správa bez dát", got[1] == ({"t": "pose", "time": 2.0}, b""))
    try:
        Reader().feed(b'{"t":"img","n":-5}\n')
        check("protokol: záporná dĺžka odmietnutá", False)
    except ValueError:
        check("protokol: záporná dĺžka odmietnutá", True)


def close(a, b, tolerance=1e-6):
    return all(abs(x - y) <= tolerance for x, y in zip(a, b))


def check_orientation(check):
    check("yaw 0° pozerá na +z", close(forward(euler_to_quat(0, 0, 0)), (0, 0, 1)))
    check("yaw 90° pozerá na +x", close(forward(euler_to_quat(90, 0, 0)), (1, 0, 0)))
    check("pitch 30° pozerá dolu", close(forward(euler_to_quat(0, 30, 0)), (0, -0.5, 0.8660254)))
    check("yaw 90° a pitch 30°", close(forward(euler_to_quat(90, 30, 0)), (0.8660254, -0.5, 0)))
    check("roll smer pohľadu nemení", close(forward(euler_to_quat(0, 0, 45)), (0, 0, 1)))


def check_coverage(check):
    c = Coverage()
    c.add_view(0.0, 0.0, 0.0, 1.0)  # at the origin, looking along +z
    check("pokrytie: bunka 2 m pred kamerou", c.seen(0.1, 2.0) == 1)
    check("pokrytie: bunka za kamerou nie", c.seen(0.1, -2.0) == 0)
    check("pokrytie: bunka mimo zorného poľa nie", c.seen(3.0, 0.5) == 0)
    check("pokrytie: bunka za dosahom nie", c.seen(0.1, 4.6) == 0)
    c.add_view(0.0, 4.0, 0.0, -1.0)  # the same spot from the other side
    check("pokrytie: z dvoch strán sú 2 smery", c.seen(0.1, 2.0) == 2)
    c.add_view(-2.0, 2.0, 1.0, 0.0)  # and from the left
    check("pokrytie: z troch strán sú 3 smery", c.seen(0.1, 2.0) == 3)
    image, corner = c.image()
    col, row = c.pixel(0.1, 2.1, corner)  # 2.0 would sit exactly on a cell edge
    check("pokrytie: tá bunka je v obrázku zelená",
          tuple(int(v) for v in image[int(row), int(col)]) == COLORS[3])


def levels(found):
    return [level for level, _ in found]


def check_alerts(check):
    a = Alerts()
    check("varovania: prvá póza nič", a.pose(0.0, (0, 0, 0), "Tracking") == [])
    check("varovania: 0,2 m za 0,1 s nie je skok", a.pose(0.1, (0.2, 0, 0), "Tracking") == [])
    check("varovania: 0,5 m za 0,1 s je skok", levels(a.pose(0.2, (0.7, 0, 0), "Tracking")) == ["WARN"])
    check("varovania: 1 m po 2 s pauze nie je skok", a.pose(2.2, (1.7, 0, 0), "Tracking") == [])
    check("varovania: strata sledovania",
          levels(a.pose(2.3, (1.7, 0, 0), "Limited", "InsufficientFeatures")) == ["ERROR"])
    check("varovania: počas straty nič nové", a.pose(2.4, (1.7, 0, 0), "Limited") == [])
    check("varovania: obnova", levels(a.pose(4.4, (1.7, 0, 0), "Tracking")) == ["INFO"])
    spin = [a.pose(5.0 + i * 0.1, (1.7, 0, 0), "Tracking", ang_dps=70.0) for i in range(15)]
    check("varovania: rýchle otáčanie hlási raz", sum(len(s) for s in spin) == 1)
    check("varovania: ticho 2,5 s", levels(a.silence(2.5)) == ["WARN"])
    check("varovania: ticho sa neopakuje", a.silence(3.0) == [])
    check("varovania: dáta znova tečú", levels(a.silence(0.0)) == ["INFO"])
    check("varovania: rozmazanie raz za 3 s",
          levels(a.sharpness(10.0, 5.0)) == ["WARN"] and a.sharpness(11.0, 5.0) == [])
    check("varovania: ostrý náhľad nič", a.sharpness(20.0, 500.0) == [])


SELFTESTS = (check_protocol, check_orientation, check_coverage, check_alerts)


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
    # Windows console defaults to cp1252 and the output is Slovak (as in frilens_eval.py).
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Živý monitor mapovania FriLens v Rerune.")
    parser.add_argument("--selftest", action="store_true", help="overí logiku bez telefónu a okna")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

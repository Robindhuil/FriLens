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


# --- drawing -----------------------------------------------------------------------

TIMELINE = "telefon"
# Not Rerun's default 9876: Blender's MCP add-on listens on 127.0.0.1:9876 on this notebook and
# a client sent there talks to Blender instead of the viewer ("h2 protocol error").
VIEWER_PORT = 9877
BLUE, RED, WHITE, GREY = (80, 160, 255), (230, 60, 60), (255, 255, 255), (190, 190, 190)
LOGS = os.path.join(os.path.expanduser("~"), "Documents", "Robin", "unity", "frilens", "logs")

BLUEPRINT = rrb.Blueprint(
    rrb.Horizontal(
        rrb.Spatial3DView(origin="world", name="3D"),
        rrb.Vertical(
            rrb.Spatial2DView(origin="coverage", name="pokrytie"),
            rrb.Spatial2DView(origin="camera", name="kamera"),
            rrb.TextLogView(origin="alerts", name="varovania"),
            rrb.TimeSeriesView(origin="stats", name="čísla"),
        ),
        column_shares=[3, 2],
    ),
)


class Chunked:
    """A growing list of points sent in entities of `size`; only the last one is re-sent."""

    def __init__(self, path, strip, size=100):
        self.path, self.strip, self.size = path, strip, size
        self.points = []

    def add(self, p, color):
        self.points.append(p)
        k = (len(self.points) - 1) // self.size
        start = k * self.size
        if self.strip:
            chunk = self.points[max(0, start - 1):]  # overlap one point so the line is unbroken
            rr.log(f"{self.path}/{k}", rr.LineStrips3D([chunk], colors=[color]))
        else:
            rr.log(f"{self.path}/{k}", rr.Points3D(self.points[start:], colors=[color], radii=0.03))


class Scene:
    """Everything that goes to Rerun, for one pass."""

    def __init__(self, rrd_path=None, viewer=True):
        rr.init("frilens_monitor")
        sinks = []
        if viewer:
            # The venv is usually not activated, so rerun.exe is not on PATH; it sits next to python.
            viewer_exe = shutil.which("rerun", path=os.path.dirname(sys.executable))
            rr.spawn(port=VIEWER_PORT, connect=False, executable_path=viewer_exe)
            sinks.append(rr.GrpcSink(f"rerun+http://127.0.0.1:{VIEWER_PORT}/proxy"))
        if rrd_path:
            sinks.append(rr.FileSink(str(rrd_path)))
        rr.set_sinks(*sinks, default_blueprint=BLUEPRINT)
        rr.log("world", rr.ViewCoordinates.LEFT_HAND_Y_UP, static=True)  # the same axes as Unity
        rr.log("world/phone/camera", rr.Pinhole(fov_y=1.0, aspect_ratio=0.75,
                                                camera_xyz=rr.ViewCoordinates.RUF,
                                                image_plane_distance=0.3), static=True)
        self.trajectory = Chunked("world/trajectory", strip=True)
        self.snaps = Chunked("world/snaps", strip=False)
        self.coverage = Coverage()
        self.snap_count = 0
        self.walked = 0.0
        self.alerts = []
        self._coverage_at = -1e9
        self._last_p = None

    def pose(self, t, p, q, tracking):
        rr.set_time(TIMELINE, duration=t)
        self.trajectory.add(p, BLUE if tracking == "Tracking" else RED)
        if tracking == "Tracking" and self._last_p is not None:
            step = math.dist(p, self._last_p)
            if step < 1.0:  # a relocalisation jump is not walking
                self.walked += step
                rr.log("stats/draha_m", rr.Scalars(self.walked))
        self._last_p = p
        rr.log("world/phone", rr.Transform3D(translation=p, quaternion=rr.Quaternion(xyzw=q)))
        if self.coverage.masks and t - self._coverage_at >= 1.0:
            self._coverage_at = t
            image, corner = self.coverage.image()
            rr.log("coverage/grid", rr.Image(image))
            rr.log("coverage/phone", rr.Points2D([self.coverage.pixel(p[0], p[2], corner)],
                                                 radii=0.5, colors=[WHITE]))

    def snap(self, t, p, q):
        rr.set_time(TIMELINE, duration=t)
        self.snaps.add(p, WHITE)
        f = forward(q)
        self.coverage.add_view(p[0], p[2], f[0], f[2])
        self.snap_count += 1
        rr.log("stats/snimky", rr.Scalars(self.snap_count))

    def preview(self, t, jpeg):
        """Shows the preview and returns its sharpness (variance of the Laplacian)."""
        rr.set_time(TIMELINE, duration=t)
        rr.log("camera/preview", rr.EncodedImage(contents=jpeg, media_type="image/jpeg"))
        gray = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var()) if gray is not None else 0.0
        rr.log("stats/ostrost", rr.Scalars(sharpness))
        return sharpness

    def points(self, t, blob):
        if len(blob) % 12:
            self.alert(t, "WARN", f"body ARCore: {len(blob)} B nie je násobok 12, zahodené")
            return
        rr.set_time(TIMELINE, duration=t)
        xyz = np.frombuffer(blob, dtype="<f4").reshape(-1, 3)
        rr.log("world/points", rr.Points3D(xyz, radii=0.01, colors=[GREY]))

    def alert(self, t, level, text):
        rr.set_time(TIMELINE, duration=t)
        rr.log("alerts", rr.TextLog(text, level=level))
        self.alerts.append((level, text))
        print(f"{t:8.1f} s  {level:<5}  {text}", flush=True)

    def close(self):
        rr.disconnect()


# --- replay ------------------------------------------------------------------------


def replay(path, scene):
    """Draws an old session log: the trajectory, the jumps the app counted, its events."""
    run = read_log(path)
    jumps = {j["time_s"]: j for j in jump_events(run) if j["time_s"] is not None}
    drawn = 0
    for row in run.rows:
        t, x, y, z = (row.get(k) for k in ("time_s", "cam_x", "cam_y", "cam_z"))
        if None in (t, x, y, z):
            continue
        q = euler_to_quat(row.get("cam_yaw") or 0.0, row.get("cam_pitch") or 0.0,
                          row.get("cam_roll") or 0.0)
        reason = row.get("not_tracking_reason") or "None"
        scene.pose(t, (x, y, z), q, "Tracking" if reason == "None" else reason)
        drawn += 1
        jump = jumps.get(t)
        if jump:
            vertical = jump["vertical_m"]
            extra = f", zvisle {vertical:+.2f} m" if vertical is not None else ""
            scene.alert(t, "WARN", f"skok {jump['size_m']:.2f} m{extra}")
        label = row.get("event") or ""
        if label:
            scene.alert(t, "ERROR" if label.startswith("tracking-lost") else "INFO", label[:300])
    return drawn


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


LOG_HEADER = ("time_s,mode,session_state,not_tracking_reason,cam_x,cam_y,cam_z,cam_yaw,cam_pitch,"
              "cam_roll,walked_m,path_raw_m,from_origin_m,jumps,jumped_m,blind_s,losses,verified,"
              "origin_anchored,overlay_anchored,probes,eye_m,since_align_s,spread_cm,spread_deg,"
              "marker,event")


def check_replay(check):
    directory = tempfile.mkdtemp(prefix="frilens-monitor-")
    path = os.path.join(directory, "frilens-20990101-000000.csv")
    lines = [LOG_HEADER]
    for i in range(20):
        jumps, jumped = (1, 1.5) if i >= 10 else (0, 0.0)
        x = 0.25 * i + (1.5 if i >= 10 else 0.0)
        reason = "InsufficientFeatures" if i == 5 else "None"
        event = {0: "frilens 9.9-test; device TestPhone; android 11",
                 5: "tracking-lost InsufficientFeatures"}.get(i, "")
        lines.append(f"{i * 0.25:.3f},Ar,SessionTracking,{reason},{x:.4f},1.4000,0.0000,90.00,0.00,"
                     f"0.00,0.000,0.000,0.000,{jumps},{jumped:.3f},0.00,0,1,0,0,0,1.25,-1.00,0.00,"
                     f"0.000,,{event}")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    rrd = os.path.join(directory, "replay.rrd")
    scene = Scene(rrd_path=rrd, viewer=False)
    drawn = replay(path, scene)
    scene.close()
    check("replay: nakreslí všetkých 20 riadkov", drawn == 20)
    check("replay: trasa má 20 bodov", len(scene.trajectory.points) == 20)
    check("replay: skok z logu", any(text.startswith("skok 1.50 m") for _, text in scene.alerts))
    check("replay: strata je ERROR",
          ("ERROR", "tracking-lost InsufficientFeatures") in scene.alerts)
    check("replay: zapíše .rrd", os.path.getsize(rrd) > 1000)


SELFTESTS = (check_protocol, check_orientation, check_coverage, check_alerts, check_replay)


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
    sub = parser.add_subparsers(dest="command")
    play = sub.add_parser("replay", help="prehrá starý log FriLens")
    play.add_argument("log")
    play.add_argument("--rrd", help="kam uložiť záznam (predvolene vedľa logu)")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.command == "replay":
        rrd = args.rrd or os.path.splitext(args.log)[0] + ".rrd"
        scene = Scene(rrd_path=rrd)
        drawn = replay(args.log, scene)
        scene.close()
        print(f"{drawn} riadkov, záznam {rrd}")
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

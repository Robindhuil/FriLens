#!/usr/bin/env python3
"""Live monitor of a FriLens mapping pass, drawn in Rerun.

    python tools/mapping/frilens_monitor.py live [--locate <logs>/frilens-…-map1-hloc]
    python tools/mapping/frilens_monitor.py replay C:/.../frilens-20261003-134724.csv
    python tools/mapping/frilens_monitor.py demo
    python tools/mapping/frilens_monitor.py --selftest

live listens on 127.0.0.1:47800, keeps `adb reverse` set up so the phone reaches it over
the cable, and draws what FriLens sends (protocol.py). replay draws an old session log.
demo pretends to be a phone, to try live without one. With --locate the monitor also answers
the phone's snapshots with the position of the map (frilens_live.py).
"""
from __future__ import annotations

import argparse
import csv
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
from monitor_passes import PassTracker, status_markdown, write_summary  # noqa: E402
from gopro import GoPro, check_gopro, find_camera  # noqa: E402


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

    def __init__(self, jump_m=0.3, jump_dt_s=0.25, spin_dps=30.0, spin_s=1.0,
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
        self._stat_flags = {}
        self._failed = None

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


    def stat(self, t, s):
        """Phone state: battery, heat, storage and the snapshot writer. Each warns once per crossing."""
        out = []

        def edge(key, bad, text, level="WARN"):
            if bad and not self._stat_flags.get(key):
                out.append((level, text))
            self._stat_flags[key] = bad

        if s.get("bat") is not None:
            edge("bat", s["bat"] < 0.15 and not s.get("chg"), f"batéria {s['bat'] * 100:.0f} %, nenabíja sa")
        # MIUI on the Redmi Note 10 Pro reports thermal status 3 (severe) just from charging at 100 %
        # with the battery at 33 °C, so 3 is not trusted on its own: 4+ or a hot battery.
        hot = (s.get("therm") or 0) >= 4 or (s.get("temp") or 0) > 42.0
        if s.get("therm") is not None or s.get("temp") is not None:
            edge("therm", hot, f"telefón sa prehrieva (tepelný stav {s.get('therm')}, "
                               f"batéria {s.get('temp')} °C)", "ERROR")
        if s.get("free") is not None:
            edge("free", s["free"] < 1e9, f"na telefóne ostáva {s['free'] / 1e9:.1f} GB")
        m = s.get("map") or {}
        if m.get("queue") is not None:
            edge("queue", m["queue"] > 10, f"zápis snímok nestíha, vo fronte {m['queue']}")
        failed = m.get("failed")
        if failed is not None:
            if self._failed is not None and failed > self._failed:
                out.append(("WARN", f"zlyhalo {failed - self._failed} snímok (spolu {failed})"))
            self._failed = failed
        return out


# --- drawing -----------------------------------------------------------------------

TIMELINE = "telefon"
# Not Rerun's default 9876: Blender's MCP add-on listens on 127.0.0.1:9876 on this notebook and
# a client sent there talks to Blender instead of the viewer ("h2 protocol error").
VIEWER_PORT = 9877
BLUE, RED, WHITE, GREY, MAP = (80, 160, 255), (230, 60, 60), (255, 255, 255), (190, 190, 190), (255, 170, 60)
LIVE_COLUMNS = (["id", "time_s", "gen", "ok", "inliers", "ms", "px", "py", "pz", "qx", "qy", "qz", "qw",
                 "cx", "cy", "cz"] + [f"r{a}{b}" for a in range(3) for b in range(3)])
LOGS = os.path.join(os.path.expanduser("~"), "Documents", "Robin", "unity", "frilens", "logs")

BLUEPRINT = rrb.Blueprint(
    rrb.Tabs(
        rrb.Horizontal(
            rrb.Spatial3DView(origin="world", name="3D"),
            rrb.Spatial2DView(origin="plan", name="pôdorys"),
            rrb.Vertical(
                rrb.TextDocumentView(origin="status", name="stav"),
                rrb.Spatial2DView(origin="camera", name="kamera"),
                rrb.TextLogView(origin="alerts", name="varovania"),
                row_shares=[3, 2, 2],
            ),
            column_shares=[3, 4, 3],
            name="Skenovanie",
        ),
        rrb.Grid(
            rrb.TimeSeriesView(origin="phone/bateria", name="batéria (%)"),
            rrb.TimeSeriesView(origin="phone/teplota", name="teplota (°C)"),
            rrb.TimeSeriesView(origin="phone/miesto", name="voľné miesto (GB)"),
            rrb.TimeSeriesView(origin="phone/fps", name="fps"),
            rrb.TimeSeriesView(origin="phone/otacanie", name="otáčanie (°/s)"),
            rrb.TimeSeriesView(origin="phone/ostrost", name="ostrosť náhľadu"),
            name="Telefón",
        ),
    ),
)


CONE_M = 1.5
HALF_FOV = math.radians(21.0)  # the same as Coverage: the phone upright, the sensor's short side


def plan_xy(p):
    """A point of ARCore space on the floor plan: +Z of ARCore is up on the screen."""
    return (p[0], -p[2])


def unique_path(path):
    """path, or path with -2, -3 … when a file of that name exists (a monitor restarted mid-session)."""
    stem, ext = os.path.splitext(path)
    k = 2
    while os.path.exists(path):
        path = f"{stem}-{k}{ext}"
        k += 1
    return path


class Chunked:
    """A growing list of points sent in entities of `size`; only the last one is re-sent."""

    def __init__(self, path, strip, size=100, plane=False):
        self.path, self.strip, self.size, self.plane = path, strip, size, plane
        self.points = []

    def add(self, p, color):
        self.points.append(p)
        k = (len(self.points) - 1) // self.size
        start = k * self.size
        if self.strip:
            chunk = self.points[max(0, start - 1):]  # overlap one point so the line is unbroken
            kind = rr.LineStrips2D if self.plane else rr.LineStrips3D
            rr.log(f"{self.path}/{k}", kind([chunk], colors=[color]))
        else:
            kind = rr.Points2D if self.plane else rr.Points3D
            rr.log(f"{self.path}/{k}", kind(self.points[start:], colors=[color],
                                            radii=0.05 if self.plane else 0.03))


class Scene:
    """Everything that goes to Rerun. One recording per app session (the log name in stat)."""

    def __init__(self, rrd_path=None, viewer=True, summary_dir=LOGS):
        self.viewer = viewer
        self.summary_dir = summary_dir
        self.rrd_dir = os.path.dirname(os.path.abspath(rrd_path)) if rrd_path else LOGS
        self.alerts = []
        self.summaries = []
        self.log = None
        self._spawned = False
        self.gopro = None  # gopro.GoPro when the monitor drives a camera
        self.live = None   # frilens_live.Live when the monitor answers where the phone is
        self._start(rrd_path)

    def _start(self, rrd_path, recording_id=None):
        rr.init("frilens_monitor", recording_id=recording_id)
        if self.viewer and not self._spawned:  # spawn needs a recording, so after the first init
            # The venv is usually not activated, so rerun.exe is not on PATH; it sits next to python.
            viewer_exe = shutil.which("rerun", path=os.path.dirname(sys.executable))
            rr.spawn(port=VIEWER_PORT, connect=False, executable_path=viewer_exe)
            self._spawned = True
        sinks = [rr.GrpcSink(f"rerun+http://127.0.0.1:{VIEWER_PORT}/proxy")] if self.viewer else []
        if rrd_path:
            sinks.append(rr.FileSink(str(rrd_path)))
        rr.set_sinks(*sinks)
        # Active, not only default: the viewer keeps its own copy of the last layout per app and
        # ignores a default once it has one, which hid the new floor plan behind yesterday's layout.
        rr.send_blueprint(BLUEPRINT, make_active=True, make_default=True)
        rr.log("world", rr.ViewCoordinates.LEFT_HAND_Y_UP, static=True)  # the same axes as Unity
        rr.log("world/phone/camera", rr.Pinhole(fov_y=1.0, aspect_ratio=0.75,
                                                camera_xyz=rr.ViewCoordinates.RUF,
                                                image_plane_distance=0.3), static=True)
        self.trajectory = Chunked("world/trajectory", strip=True)
        self.snaps = Chunked("world/snaps", strip=False)
        self.plan_trajectory = Chunked("plan/trajectory", strip=True, plane=True)
        self.plan_snaps = Chunked("plan/snaps", strip=False, plane=True)
        self.coverage = Coverage()
        self.passes = PassTracker(self.log)
        self.snap_count = 0
        self.walked = 0.0
        self.stat_last = {}
        self.tracking = "?"
        self.lost = None          # (start, end) of the last loss of tracking
        self.cable_s = 0.0
        self.ang = 0.0
        self.sharp = None
        self.t = 0.0
        self._lost_since = None
        self._last_p = None
        self._map_drawn = False
        self._coverage_at = -1e9
        self._status_at = -1e9

    def session(self, log):
        """A new app session: close its passes, then a new recording and .rrd named after the log."""
        self._finish()
        rr.disconnect()
        self.log = log
        self._start(unique_path(os.path.join(self.rrd_dir, f"monitor-{log}.rrd")), recording_id=log)

    def pose(self, t, p, q, tracking, ang=None):
        rr.set_time(TIMELINE, duration=t)
        self.t = t
        ok = tracking == "Tracking"
        self.trajectory.add(p, BLUE if ok else RED)
        self.plan_trajectory.add(plan_xy(p), BLUE if ok else RED)
        if ok and self._last_p is not None:
            step = math.dist(p, self._last_p)
            if step < 1.0:  # a relocalisation jump is not walking
                self.walked += step
        self._last_p = p
        if not ok and self._lost_since is None:
            self._lost_since = t
        if ok and self._lost_since is not None:
            self.lost = (self._lost_since, t)
            self._lost_since = None
        self.tracking = tracking
        self.passes.pose(t, p, ok)
        rr.log("world/phone", rr.Transform3D(translation=p, quaternion=rr.Quaternion(xyzw=q)))
        if ang is not None:
            self.ang = ang
            rr.log("phone/otacanie/rychlost", rr.Scalars(ang))
            rr.log("phone/otacanie/hranica", rr.Scalars(30.0))
        rr.log("plan/phone", rr.Points2D([plan_xy(p)], radii=0.08, colors=[WHITE]))
        f = forward(q)
        if math.hypot(f[0], f[2]) >= 0.3:
            heading = math.atan2(f[0], -f[2])  # on the plan: x right, y = -z
            ends = [(p[0] + CONE_M * math.sin(heading + a), -p[2] - CONE_M * math.cos(heading + a))
                    for a in (-HALF_FOV, HALF_FOV)]
            rr.log("plan/cone", rr.LineStrips2D([[ends[0], plan_xy(p), ends[1]]], colors=[WHITE]))
        else:
            rr.log("plan/cone", rr.Clear(recursive=False))
        if t - self._coverage_at >= 1.0:
            self._coverage_at = t
            self.draw_coverage()
        if t - self._status_at >= 1.0:
            self._status_at = t
            rr.log("status", rr.TextDocument(status_markdown(self.status_fields()),
                                             media_type=rr.MediaType.MARKDOWN))

    def draw_coverage(self):
        cells = self.coverage.cells()
        if not cells:
            return
        c = self.coverage.cell
        rr.log("plan/coverage", rr.Boxes2D(
            centers=[((ix + 0.5) * c, -(iz + 0.5) * c) for ix, iz, _ in cells],
            half_sizes=[(0.48 * c, 0.48 * c)] * len(cells),
            colors=[COLORS[min(n, 3)] + (150,) for *_, n in cells]))
        xs = [ix for ix, _, _ in cells]
        zs = [iz for _, iz, _ in cells]
        x0, x1 = math.floor(min(xs) * c) - 1, math.ceil((max(xs) + 1) * c) + 1
        y0, y1 = -math.ceil((max(zs) + 1) * c) - 1, -math.floor(min(zs) * c) + 1
        lines = ([[(x, y0), (x, y1)] for x in range(x0, x1 + 1)]
                 + [[(x0, y), (x1, y)] for y in range(y0, y1 + 1)])
        rr.log("plan/grid", rr.LineStrips2D(lines, colors=[(90, 90, 90)], radii=0.005, draw_order=5))

    def status_fields(self):
        s = self.stat_last
        m = s.get("map") or {}
        current = self.passes.current
        f = {"mapping": bool(m.get("on")), "pass_n": m.get("n"),
             "pass_s": (self.t - current["_start"]) if current else 0,
             "saved": m.get("saved"), "failed": m.get("failed"), "queue": m.get("queue"),
             "coverage": self.coverage.stats(),
             "walked": current["_draha"] if current else self.walked,
             "tracking": self.tracking, "cable_s": self.cable_s, "ang": self.ang, "sharp": self.sharp,
             "bat": s.get("bat"), "chg": s.get("chg"), "temp": s.get("temp"), "therm": s.get("therm"),
             "free": s.get("free"), "fps": s.get("fps"),
             "place": self.live.line() if self.live else None,
             "gopro": self.gopro.line() if self.gopro else None}
        if self._lost_since is not None:
            f["lost_now_s"] = self.t - self._lost_since
        elif self.lost is not None:
            f["lost_ago_s"], f["lost_len_s"] = self.t - self.lost[1], self.lost[1] - self.lost[0]
        return f

    def snap(self, t, p, q):
        rr.set_time(TIMELINE, duration=t)
        self.snaps.add(p, WHITE)
        self.plan_snaps.add(plan_xy(p), WHITE)
        f = forward(q)
        if math.hypot(f[0], f[2]) >= 0.3:  # straight at the floor or ceiling: no heading to speak of
            self.coverage.add_view(p[0], p[2], f[0], f[2])
            self.passes.snap(p[0], p[2], f[0], f[2])
        self.snap_count += 1

    def placed(self, question, answer, pose):
        """One answered snapshot: the map where the phone was told to draw it, and a row of
        <pass>-live.csv with the camera in the map (axes of localize's results.csv)."""
        rr.set_time(TIMELINE, duration=question.get("time", self.t))
        if answer["ok"]:
            if not self._map_drawn:  # not before the first answer: nobody knows where it lies
                rr.log("world/map", rr.Points3D(self.live.cloud, radii=0.012, colors=[MAP]), static=True)
                self._map_drawn = True
            rr.log("world/map", rr.Transform3D(translation=answer["p"], quaternion=rr.Quaternion(xyzw=answer["q"])))
        if self.log is None:
            return
        path = os.path.join(self.summary_dir, f"{self.log}-map{(self.stat_last.get('map') or {}).get('n', 0)}-live.csv")
        new = not os.path.exists(path)
        with open(path, "a", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            if new:
                writer.writerow(LIVE_COLUMNS)
            where = [*answer["p"], *answer["q"]] if answer["ok"] else [""] * 7
            camera = [f"{v:.6f}" for v in (*pose[0], *pose[1].ravel())] if pose else [""] * 12
            writer.writerow([answer["id"], question.get("time"), answer["gen"], int(answer["ok"]),
                             answer["inl"], answer["ms"], *where, *camera])

    def stat(self, t, s):
        if s.get("log") and s["log"] != self.log:
            self.session(s["log"])
        rr.set_time(TIMELINE, duration=t)
        self.stat_last = s
        for key, path, scale in (("bat", "phone/bateria", 100.0), ("temp", "phone/teplota", 1.0),
                                 ("free", "phone/miesto", 1e-9), ("fps", "phone/fps", 1.0)):
            if s.get(key) is not None:
                rr.log(path, rr.Scalars(s[key] * scale))
        done = self.passes.stat(t, s)
        if done:
            self._write(done)

    def preview(self, t, jpeg):
        """Shows the preview and returns its sharpness (variance of the Laplacian)."""
        rr.set_time(TIMELINE, duration=t)
        rr.log("camera/preview", rr.EncodedImage(contents=jpeg, media_type="image/jpeg"))
        gray = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
        self.sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var()) if gray is not None else 0.0
        rr.log("phone/ostrost", rr.Scalars(self.sharp))
        return self.sharp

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
        self.passes.alert(text)
        print(f"{t:8.1f} s  {level:<5}  {text}", flush=True)

    def cable_gap(self, seconds):
        self.cable_s += seconds
        self.passes.cable(seconds)

    def _write(self, summary):
        stem = write_summary(self.summary_dir, summary)
        self.summaries.append(summary)
        self.alert(self.t, "INFO", f"prechod {summary['prechod']} uložený: {summary['snimky']} snímok, "
                                   f"{summary['zelene_pct']:.0f} % zelených, súhrn {os.path.basename(stem)}.md")

    def _finish(self):
        done = self.passes.finish()
        if done:
            self._write(done)

    def close(self):
        self._finish()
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


# --- live --------------------------------------------------------------------------


def find_adb():
    """The adb that came with Unity, the one pull-logs.ps1 uses; else whatever is on PATH."""
    pattern = (r"C:\Program Files\Unity\Hub\Editor\*\Editor\Data\PlaybackEngines"
               r"\AndroidPlayer\SDK\platform-tools\adb.exe")
    found = sorted(glob.glob(pattern), reverse=True)
    return found[0] if found else shutil.which("adb")


def adb_reverse(adb, port):
    try:
        done = subprocess.run([adb, "reverse", f"tcp:{port}", f"tcp:{port}"],
                              capture_output=True, timeout=5)
        return done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def listen(port):
    server = socket.create_server(("127.0.0.1", port))
    server.settimeout(1.0)
    return server


def dispatch(scene, alerts, header, blob, counts, gopro=None, live=None):
    """One message from the phone. Returns its time, so warnings can be placed on the timeline."""
    kind = header.get("t")
    t = float(header.get("time", 0.0))
    counts[kind] = counts.get(kind, 0) + 1
    if gopro is not None:
        gopro.heard(t)
        if kind == "stat":
            gopro.stat(header)
    found = []
    if kind == "pose":
        p, q = tuple(header["p"]), tuple(header["q"])
        tracking = header.get("tr", "?")
        ang = float(header.get("ang", 0.0))
        scene.pose(t, p, q, tracking, ang)
        found = alerts.pose(t, p, tracking, header.get("why", ""), ang)
    elif kind == "stat":
        scene.stat(t, header)
        found = alerts.stat(t, header)
    elif kind == "snap":
        scene.snap(t, tuple(header["p"]), tuple(header["q"]))
    elif kind == "img":
        found = alerts.sharpness(t, scene.preview(t, blob))
    elif kind == "points":
        scene.points(t, blob)
    elif kind == "ask" and live is not None:
        live.ask(header, blob)
    # anything else: a newer phone may send more than this monitor knows; ignore it
    if gopro is not None:
        found = [*found, *gopro.drain()]
    if live is not None:
        for question, answer, pose, error in live.drain():
            scene.placed(question, answer, pose)
            if error:
                found = [*found, ("ERROR", error)]
    for level, text in found:
        scene.alert(t, level, text)
    return t


def receive(connection, scene, alerts, counts, gopro=None, live=None):
    """One phone connection, until it closes or the stream breaks."""
    connection.settimeout(0.5)
    reader = Reader()
    heard = time.monotonic()
    phone_t = 0.0
    while True:
        try:
            data = connection.recv(1 << 16)
        except socket.timeout:
            for level, text in alerts.silence(time.monotonic() - heard):
                scene.alert(phone_t, level, text)
            continue
        except OSError:
            break
        if not data:
            break
        gap = time.monotonic() - heard
        if gap >= alerts.silence_s:
            scene.cable_gap(gap)
        heard = time.monotonic()
        for level, text in alerts.silence(0.0):
            scene.alert(phone_t, level, text)
        try:
            for header, blob in reader.feed(data):
                phone_t = dispatch(scene, alerts, header, blob, counts, gopro, live)
        except (ValueError, KeyError, TypeError) as error:
            scene.alert(phone_t, "ERROR", f"rozbitá správa, spojenie sa zahodí: {error!r}")
            break
    return phone_t


def serve(scene, server, alerts, adb=None, once=False, counts=None, gopro=None, live=None):
    """Takes the phone again after every disconnect; keeps adb reverse alive meanwhile."""
    counts = {} if counts is None else counts
    port = server.getsockname()[1]
    reversed_ok = None
    reversed_at = -1e9
    while True:
        if adb and time.monotonic() - reversed_at >= 3.0:
            reversed_at = time.monotonic()
            ok = adb_reverse(adb, port)
            if ok != reversed_ok:
                print("adb reverse nastavené, čakám na FriLens" if ok else
                      "telefón cez adb nevidno: kábel, USB ladenie, potvrdenie na telefóne?",
                      flush=True)
                reversed_ok = ok
        try:
            connection, _ = server.accept()
        except socket.timeout:
            continue
        print("telefón pripojený", flush=True)
        with connection:
            if live is not None:
                live.connected(connection)
            phone_t = receive(connection, scene, alerts, counts, gopro, live)
        scene.alert(phone_t, "WARN", "spojenie s telefónom skončilo")
        if once:
            return counts


def demo(port, seconds=40.0, realtime=True):
    """Pretends to be a phone: a loop around a 4 m room, one jump, one loss, two mapping
    passes and a battery that runs low."""
    rng = np.random.default_rng(7)
    step = 0.1
    last_snap = None
    ticks = int(round(seconds / step))
    on = lambda t: 0.5 <= t < 18.0 or t >= 20.0  # two passes with a pause
    number = lambda t: 1 if t < 19.0 else 2
    saved = {1: 0, 2: 0}
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        for tick in range(ticks):
            t = round(tick * step, 3)
            angle = t / 8.0
            p = [2.0 * math.sin(angle), 1.4, 2.0 * math.cos(angle)]
            if t >= 15.0:
                p[0] += 0.8  # a relocalisation jump
            q = euler_to_quat(math.degrees(angle), 10.0, 0.0)  # outwards and a bit down
            lost = 25.0 <= t < 27.0
            sock.sendall(encode({"t": "pose", "time": t, "p": p, "q": q,
                                 "tr": "Limited" if lost else "Tracking",
                                 "why": "InsufficientFeatures" if lost else "None",
                                 "ang": math.degrees(1 / 8.0)}))
            if on(t) and (last_snap is None or math.dist(p, last_snap[0]) >= 0.3
                          or abs(angle - last_snap[1]) >= math.radians(10)):
                sock.sendall(encode({"t": "snap", "time": t, "p": p, "q": q}))
                saved[number(t)] += 1
                last_snap = (p, angle)
            if tick % 5 == 0:
                noise = rng.integers(0, 255, (240, 320), dtype=np.uint8)
                _, jpeg = cv2.imencode(".jpg", noise)
                sock.sendall(encode({"t": "img", "time": t}, jpeg.tobytes()))
            if tick % 10 == 0:
                cloud = (np.array(p, np.float32) + rng.normal(0, 1.5, (60, 3))).astype("<f4")
                sock.sendall(encode({"t": "points", "time": t}, cloud.tobytes()))
            if tick % 10 == 0:
                sock.sendall(encode({
                    "t": "stat", "time": t, "log": "frilens-demo", "bat": round(max(0.1, 0.2 - 0.003 * t), 3),
                    "chg": False, "temp": round(31.0 + 0.05 * t, 1), "therm": 0, "free": 4.2e9, "fps": 30.0,
                    "map": {"on": on(t), "n": number(t), "saved": saved[number(t)], "failed": 0, "queue": 0}}))
            if realtime:
                time.sleep(step)
    return ticks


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
    c2 = Coverage()
    c2.add_view(0.0, 0.0, 0.0, 1.0)
    cells, n1, n2, n3 = c2.stats()
    check("pokrytie: z jedného pohľadu sú všetky bunky červené", cells > 0 and n1 == cells)
    c2.add_view(0.0, 4.0, 0.0, -1.0)
    cells, n1, n2, n3 = c2.stats()
    check("pokrytie: súčty sedia", n1 + n2 + n3 == cells and n2 > 0
          and len(c2.cells()) == cells)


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
    b = Alerts()
    ok = {"bat": 0.5, "chg": False, "therm": 0, "free": 5e9, "map": {"queue": 0, "failed": 0}}
    check("stat: v poriadku nič", b.stat(1.0, ok) == [])
    low = dict(ok, bat=0.1)
    check("stat: batéria pod 15 %", levels(b.stat(2.0, low)) == ["WARN"] and b.stat(3.0, low) == [])
    check("stat: nabíjanie batériu ospravedlní", Alerts().stat(1.0, dict(low, chg=True)) == [])
    check("stat: stav 3 pri chladnej batérii nie je poplach", b.stat(3.5, dict(low, therm=3, temp=33.0)) == [])
    check("stat: prehrievanie", levels(b.stat(4.0, dict(low, therm=4, temp=33.0))) == ["ERROR"])
    check("stat: horúca batéria", levels(Alerts().stat(1.0, dict(ok, temp=44.0))) == ["ERROR"])
    check("stat: miesto a fronta", sorted(levels(b.stat(5.0, dict(low, therm=4, free=0.5e9,
          map={"queue": 12, "failed": 0})))) == ["WARN", "WARN"])
    check("stat: nové zlyhané snímky", any("zlyhal" in text for _, text in
          b.stat(6.0, dict(low, therm=4, free=0.5e9, map={"queue": 12, "failed": 2}))))


LOG_HEADER = ("time_s,mode,session_state,not_tracking_reason,cam_x,cam_y,cam_z,cam_yaw,cam_pitch,"
              "cam_roll,walked_m,path_raw_m,from_origin_m,jumps,jumped_m,blind_s,losses,verified,"
              "origin_anchored,overlay_anchored,probes,eye_m,since_align_s,spread_cm,spread_deg,"
              "marker,event")


def check_passes(check):
    p = PassTracker("frilens-test")
    check("prechody: vypnuté mapovanie nič", p.stat(0.0, {"map": {"on": False, "n": 0}}) is None)
    check("prechody: zapnutie nič nevráti", p.stat(1.0, {"bat": 0.8, "map": {"on": True, "n": 1}}) is None)
    for i in range(11):  # 1 m forward in 10 steps, then a 2 s loss, then a jump that is not walking
        p.pose(1.0 + 0.1 * i, (0.0, 1.4, 0.1 * i), True)
    p.pose(2.2, (0.0, 1.4, 1.0), False)
    p.pose(4.2, (0.0, 1.4, 1.0), True)
    p.pose(4.3, (0.0, 1.4, 3.0), True)
    p.snap(0.0, 0.0, 0.0, 1.0)
    p.alert("skok 2.00 m za 0.10 s")
    p.alert("rozmazané, ostrosť 5 pod prahom 10")
    p.cable(2.5)
    p.stat(5.0, {"bat": 0.75, "temp": 33.0, "free": 4.5e9, "fps": 30.0,
                 "map": {"on": True, "n": 1, "saved": 10, "failed": 0}})
    s = p.stat(6.0, {"bat": 0.74, "temp": 32.0, "fps": 29.0,
                     "map": {"on": False, "n": 1, "saved": 12, "failed": 1}})
    check("prechody: vypnutie vráti súhrn", s is not None and s["prechod"] == 1)
    check("prechody: snímky z poslednej správy", s["snimky"] == 12 and s["zlyhane"] == 1)
    check("prechody: dráha bez skoku", abs(s["draha_m"] - 1.0) < 1e-6)
    check("prechody: strata a naslepo", s["straty"] == 1 and s["naslepo_s"] == 2.0)
    check("prechody: varovania", s["skoky"] == 1 and s["rozmazane"] == 1 and s["kabel_s"] == 2.5)
    check("prechody: telefón", (s["bateria_zac"], s["bateria_kon"], s["teplota_max"], s["miesto_kon_gb"],
                                s["fps_median"]) == (80, 74, 33.0, 4.5, 29.5))
    check("prechody: pokrytie", s["bunky"] > 0 and s["cervene_pct"] == 100.0)
    p.stat(7.0, {"map": {"on": True, "n": 2}})
    s2 = p.stat(8.0, {"map": {"on": True, "n": 3}})
    check("prechody: nové číslo uzavrie starý", s2 is not None and s2["prechod"] == 2
          and p.current["prechod"] == 3)

    directory = tempfile.mkdtemp(prefix="frilens-passes-")
    write_summary(directory, s)
    write_summary(directory, s2)
    with open(os.path.join(directory, "prechody.csv"), encoding="utf-8") as handle:
        rows = handle.read().splitlines()
    check("súhrn: hlavička a dva riadky", len(rows) == 3 and rows[0].startswith("log,prechod,"))
    check("súhrn: md a json", os.path.exists(os.path.join(directory, "frilens-test-map1-monitor.md"))
          and os.path.exists(os.path.join(directory, "frilens-test-map1-monitor.json")))

    text = status_markdown({"mapping": True, "pass_n": 2, "pass_s": 192, "saved": 184, "failed": 0,
                            "queue": 1, "coverage": (10, 2, 3, 5), "walked": 38.4,
                            "tracking": "Tracking", "bat": 0.64, "chg": True, "fps": 30.0, "ang": 22.0})
    check("stav: hlavička a pokrytie", text.startswith("## MAPUJE · prechod 2 · 03:12")
          and "50 % zelených" in text and "batéria 64 % (nabíja)" in text)
    check("stav: nemapuje", status_markdown({"coverage": (0, 0, 0, 0)}).startswith("## NEMAPUJE"))
    check("stav: riadok GoPro", "| GoPro | nahráva 00:12 · batéria 69 % |"
          in status_markdown({"coverage": (0, 0, 0, 0), "gopro": "nahráva 00:12 · batéria 69 %"}))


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
    scene = Scene(rrd_path=rrd, viewer=False, summary_dir=directory)
    drawn = replay(path, scene)
    scene.close()
    check("replay: nakreslí všetkých 20 riadkov", drawn == 20)
    check("replay: trasa má 20 bodov", len(scene.trajectory.points) == 20)
    check("replay: skok z logu", any(text.startswith("skok 1.50 m") for _, text in scene.alerts))
    check("replay: strata je ERROR",
          ("ERROR", "tracking-lost InsufficientFeatures") in scene.alerts)
    check("replay: zapíše .rrd", os.path.getsize(rrd) > 1000)


def check_live(check):
    directory = tempfile.mkdtemp(prefix="frilens-monitor-")
    scene = Scene(rrd_path=os.path.join(directory, "live.rrd"), viewer=False, summary_dir=directory)
    server = listen(0)  # any free port
    counts = {}
    worker = threading.Thread(target=serve, args=(scene, server, Alerts()),
                              kwargs={"once": True, "counts": counts}, daemon=True)
    worker.start()
    sent = demo(server.getsockname()[1], seconds=3.0, realtime=False)
    worker.join(timeout=20)
    scene.close()
    server.close()
    check("živé: server skončí po odpojení", not worker.is_alive())
    check("živé: prišlo všetkých 30 póz", sent == 30 and counts.get("pose") == 30)
    check("živé: 6 náhľadov a 3 várky bodov", counts.get("img") == 6 and counts.get("points") == 3)
    check("živé: prišli snímky", counts.get("snap", 0) >= 2)
    check("živé: pokrytie má bunky", len(scene.coverage.masks) > 0)
    check("živé: 3 správy stat", counts.get("stat") == 3)
    check("živé: súhrn prechodu", os.path.exists(os.path.join(directory, "frilens-demo-map1-monitor.md"))
          and os.path.exists(os.path.join(directory, "prechody.csv")))


def check_session(check):
    directory = tempfile.mkdtemp(prefix="frilens-monitor-")
    scene = Scene(rrd_path=os.path.join(directory, "first.rrd"), viewer=False, summary_dir=directory)
    scene.stat(0.0, {"log": "frilens-a", "map": {"on": True, "n": 1, "saved": 1}})
    scene.pose(0.5, (0.0, 1.4, 0.0), (0.0, 0.0, 0.0, 1.0), "Tracking", 5.0)
    scene.snap(0.5, (0.0, 1.4, 0.0), (0.0, 0.0, 0.0, 1.0))
    scene.stat(1.0, {"log": "frilens-b", "map": {"on": False, "n": 0}})
    scene.close()
    names = set(os.listdir(directory))
    check("nahrávky: jedna na každý log", {"monitor-frilens-a.rrd", "monitor-frilens-b.rrd"} <= names)
    check("nahrávky: prechod sa uzavrie pri novom logu", "frilens-a-map1-monitor.md" in names)


def check_gopro_link(check):
    class FakeGoPro:
        def __init__(self):
            self.heard_t, self.stats = None, []

        def heard(self, t):
            self.heard_t = t

        def stat(self, s):
            self.stats.append(s)

        def drain(self):
            return [("ERROR", "GoPro nenahráva")]

        def line(self):
            return "nahráva 00:03"

    directory = tempfile.mkdtemp(prefix="frilens-monitor-")
    scene = Scene(rrd_path=os.path.join(directory, "g.rrd"), viewer=False, summary_dir=directory)
    fake = FakeGoPro()
    scene.gopro = fake
    dispatch(scene, Alerts(), {"t": "stat", "time": 12.5, "log": "frilens-g", "map": {"on": True, "n": 1}},
             b"", {}, fake)
    line = scene.status_fields().get("gopro")
    scene.close()
    check("gopro v monitore: čas telefónu a stat idú ďalej", fake.heard_t == 12.5 and fake.stats[0]["map"]["on"])
    check("gopro v monitore: varovanie GoPro ide do zoznamu", ("ERROR", "GoPro nenahráva") in scene.alerts)
    check("gopro v monitore: riadok v stave", line == "nahráva 00:03")


def check_locate_link(check):
    """The phone asks over a real port, the answer comes back and is written down."""
    class FakeLive:
        cloud = np.ones((4, 3), "<f4")

        def __init__(self):
            self.done = []

        def connected(self, connection):
            self.connection = connection

        def ask(self, header, jpeg):
            ok = jpeg == b"znama"
            answer = {"t": "place", "id": header["id"], "gen": 0, "ok": ok, "inl": 300 if ok else 3, "ms": 900}
            if ok:
                answer |= {"p": [1.0, 0.0, 2.0], "q": [0.0, 0.0, 0.0, 1.0]}
            self.connection.sendall(encode(answer))
            self.done.append((header, answer, (np.zeros(3), np.eye(3)) if ok else None, None if ok else "zlá otázka"))

        def drain(self):
            out, self.done = self.done, []
            return out

        def line(self):
            return "300 bodov, 0.9 s"

    directory = tempfile.mkdtemp(prefix="frilens-monitor-")
    scene = Scene(rrd_path=os.path.join(directory, "l.rrd"), viewer=False, summary_dir=directory)
    scene.live = FakeLive()
    server = listen(0)
    worker = threading.Thread(target=serve, args=(scene, server, Alerts()),
                              kwargs={"once": True, "live": scene.live}, daemon=True)
    worker.start()
    got, reader = [], Reader()
    with socket.create_connection(("127.0.0.1", server.getsockname()[1]), timeout=5) as sock:
        sock.sendall(encode({"t": "stat", "time": 1.0, "log": "frilens-l", "map": {"on": True, "n": 2}}))
        for number, jpeg in enumerate((b"znama", b"neznama")):
            sock.sendall(encode({"t": "ask", "id": number, "time": 1.5 + number}, jpeg))
        while len(got) < 2:
            got += reader.feed(sock.recv(1 << 16))
    worker.join(timeout=20)
    line = scene.status_fields()["place"]
    scene.close()
    server.close()
    with open(os.path.join(directory, "frilens-l-map2-live.csv"), encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    check("poloha: odpovede idú späť tým istým spojením", [h["ok"] for h, _ in got] == [True, False])
    check("poloha: záznam má nájdenú aj nenájdenú", [r["ok"] for r in rows] == ["1", "0"]
          and rows[0]["pz"] == "2.0" and float(rows[0]["r11"]) == 1 and rows[1]["px"] == "" and rows[1]["r22"] == "")
    check("poloha: chyba ide do varovaní", ("ERROR", "zlá otázka") in scene.alerts)
    check("poloha: riadok v stave", line in status_markdown({"place": line}))


SELFTESTS = (check_protocol, check_orientation, check_coverage, check_alerts, check_passes,
             check_replay,
             check_live, check_session, check_gopro_link, check_locate_link, check_gopro)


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
    live = sub.add_parser("live", help="prijíma dáta z telefónu cez kábel")
    live.add_argument("--port", type=int, default=PORT)
    live.add_argument("--rrd", help="kam uložiť záznam (predvolene k logom)")
    live.add_argument("--blur", type=float, default=10.0, help="prah ostrosti náhľadu (480 px)")
    live.add_argument("--gopro", nargs="?", const="auto", metavar="IP",
                      help="ovláda GoPro cez USB s každým prechodom; bez IP ju nájde sama")
    live.add_argument("--locate", metavar="MAPA",
                      help="hľadá snímky telefónu v tejto mape (…-hloc) a posiela mu jej polohu")
    fake = sub.add_parser("demo", help="tvári sa ako telefón, na skúšku bez telefónu")
    fake.add_argument("--port", type=int, default=PORT)
    fake.add_argument("--seconds", type=float, default=40.0)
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
    if args.command == "demo":
        print(f"odoslaných {demo(args.port, args.seconds)} póz")
        return 0
    if args.command == "live":
        adb = find_adb()
        if not adb:
            print("adb sa nenašiel; v Unity Hube treba modul Android Build Support",
                  file=sys.stderr)
            return 1
        locating = None
        if args.locate:
            if not os.path.exists(os.path.join(args.locate, "alignment.json")):
                print(f"{args.locate} nie je hotová mapa, chýba alignment.json", file=sys.stderr)
                return 1
            from frilens_live import Live  # torch and hloc, only when needed
            print("nahrávam siete a mapu, asi 15 s", flush=True)
            locating = Live(args.locate)
        rrd = args.rrd or os.path.join(LOGS, time.strftime("monitor-%Y%m%d-%H%M%S.rrd"))
        os.makedirs(os.path.dirname(os.path.abspath(rrd)), exist_ok=True)
        scene = Scene(rrd_path=rrd)
        scene.live = locating
        gopro = None
        if args.gopro:
            ip = find_camera() if args.gopro == "auto" else args.gopro
            if not ip:
                print("GoPro na USB nevidno: kábel, režim USB GoPro Connect?", file=sys.stderr)
                scene.close()
                return 1
            gopro = GoPro(f"http://{ip}:8080", LOGS).start()
            scene.gopro = gopro
            print(f"GoPro na {ip}", flush=True)
        try:
            serve(scene, listen(args.port), Alerts(blur=args.blur), adb=adb, gopro=gopro, live=locating)
        except KeyboardInterrupt:
            pass
        finally:
            if gopro:
                gopro.close()
            scene.close()
            print(f"záznam {rrd}")
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

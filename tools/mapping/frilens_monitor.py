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
from monitor_passes import PassTracker, status_markdown, write_summary  # noqa: E402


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
        if s.get("therm") is not None:
            edge("therm", s["therm"] >= 3, f"telefón sa prehrieva (tepelný stav {s['therm']})", "ERROR")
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
        if math.hypot(f[0], f[2]) >= 0.3:  # straight at the floor or ceiling: no heading to speak of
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


def dispatch(scene, alerts, header, blob, counts):
    """One message from the phone. Returns its time, so warnings can be placed on the timeline."""
    kind = header.get("t")
    t = float(header.get("time", 0.0))
    counts[kind] = counts.get(kind, 0) + 1
    found = []
    if kind == "pose":
        p, q = tuple(header["p"]), tuple(header["q"])
        tracking = header.get("tr", "?")
        scene.pose(t, p, q, tracking)
        found = alerts.pose(t, p, tracking, header.get("why", ""), float(header.get("ang", 0.0)))
    elif kind == "snap":
        scene.snap(t, tuple(header["p"]), tuple(header["q"]))
    elif kind == "img":
        found = alerts.sharpness(t, scene.preview(t, blob))
    elif kind == "points":
        scene.points(t, blob)
    # anything else: a newer phone may send more than this monitor knows; ignore it
    for level, text in found:
        scene.alert(t, level, text)
    return t


def receive(connection, scene, alerts, counts):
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
        heard = time.monotonic()
        for level, text in alerts.silence(0.0):
            scene.alert(phone_t, level, text)
        try:
            for header, blob in reader.feed(data):
                phone_t = dispatch(scene, alerts, header, blob, counts)
        except (ValueError, KeyError, TypeError) as error:
            scene.alert(phone_t, "ERROR", f"rozbitá správa, spojenie sa zahodí: {error!r}")
            break
    return phone_t


def serve(scene, server, alerts, adb=None, once=False, counts=None):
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
            phone_t = receive(connection, scene, alerts, counts)
        scene.alert(phone_t, "WARN", "spojenie s telefónom skončilo")
        if once:
            return counts


def demo(port, seconds=40.0, realtime=True):
    """Pretends to be a phone: a loop around a 4 m room, one jump, one loss."""
    rng = np.random.default_rng(7)
    step = 0.1
    last_snap = None
    ticks = int(round(seconds / step))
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
            if (last_snap is None or math.dist(p, last_snap[0]) >= 0.3
                    or abs(angle - last_snap[1]) >= math.radians(10)):
                sock.sendall(encode({"t": "snap", "time": t, "p": p, "q": q}))
                last_snap = (p, angle)
            if tick % 5 == 0:
                noise = rng.integers(0, 255, (240, 320), dtype=np.uint8)
                _, jpeg = cv2.imencode(".jpg", noise)
                sock.sendall(encode({"t": "img", "time": t}, jpeg.tobytes()))
            if tick % 10 == 0:
                cloud = (np.array(p, np.float32) + rng.normal(0, 1.5, (60, 3))).astype("<f4")
                sock.sendall(encode({"t": "points", "time": t}, cloud.tobytes()))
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
    check("stat: prehrievanie", levels(b.stat(4.0, dict(low, therm=3))) == ["ERROR"])
    check("stat: miesto a fronta", sorted(levels(b.stat(5.0, dict(low, therm=3, free=0.5e9,
          map={"queue": 12, "failed": 0})))) == ["WARN", "WARN"])
    check("stat: nové zlyhané snímky", any("zlyhal" in text for _, text in
          b.stat(6.0, dict(low, therm=3, free=0.5e9, map={"queue": 12, "failed": 2}))))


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


def check_live(check):
    directory = tempfile.mkdtemp(prefix="frilens-monitor-")
    scene = Scene(rrd_path=os.path.join(directory, "live.rrd"), viewer=False)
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


SELFTESTS = (check_protocol, check_orientation, check_coverage, check_alerts, check_passes,
             check_replay,
             check_live)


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
        rrd = args.rrd or os.path.join(LOGS, time.strftime("monitor-%Y%m%d-%H%M%S.rrd"))
        os.makedirs(os.path.dirname(os.path.abspath(rrd)), exist_ok=True)
        scene = Scene(rrd_path=rrd)
        try:
            serve(scene, listen(args.port), Alerts(blur=args.blur), adb=adb)
        except KeyboardInterrupt:
            pass
        finally:
            scene.close()
            print(f"záznam {rrd}")
        return 0
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

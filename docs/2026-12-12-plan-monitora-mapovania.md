# Plán implementácie: monitor mapovania v Rerune

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Cieľ:** `tools/mapping/frilens_monitor.py` kreslí mapovací prechod v Rerune naživo z telefónu
cez kábel a vie prehrať starý log FriLens.

**Architektúra:** Tri súbory v `tools/mapping`. `protocol.py` je formát správ medzi telefónom
a notebookom. `view_coverage.py` je mriežka pokrytia. `frilens_monitor.py` obsahuje varovania,
kreslenie do Rerunu, server, prehrávanie, falošný telefón a `--selftest`. Log sa číta funkciami
z `tools/frilens_eval.py`, nič sa neduplikuje.

**Technológie:** Python 3.12 v `%USERPROFILE%\frilens-venv`, Rerun SDK 0.46.1, numpy, OpenCV.
Testy sú `--selftest` ako vo `frilens_eval.py`: kontroly s menom, `ok` alebo `CHYBA`, návratový
kód 1 pri chybe.

**Spec:** [návrh domáceho testu](2026-12-12-navrh-domaceho-testu-mapovania.md), časti
*Spojenie s notebookom* a *Monitor*. Toto je prvý z troch plánov; mapovací režim vo FriLens
a `frilens_map.py` budú mať vlastné.

**Unity sa v tomto pláne nepoužíva.**

---

## Súbory

| súbor | čo robí |
|---|---|
| `tools/mapping/protocol.py` (nový) | `encode()` a `Reader`: riadok JSON a za ním binárne dáta s dĺžkou v hlavičke |
| `tools/mapping/view_coverage.py` (nový) | `Coverage`: mriežka 0,5 m, 8 smerov pohľadu, obrázok na kreslenie |
| `tools/mapping/frilens_monitor.py` (nový) | orientácia z Unity, `Alerts`, `Scene`, `replay`, `serve`, `demo`, `--selftest`, CLI |
| `tools/mapping/README.md` (zmena) | ako sa monitor spúšťa |

Príkaz na Python v celom pláne (PowerShell, z koreňa repa):

```powershell
& "$env:USERPROFILE\frilens-venv\Scripts\python.exe" tools\mapping\frilens_monitor.py --selftest
```

V pláne sa skracuje na `PY tools\mapping\frilens_monitor.py --selftest`.

Commity nesmú mať trailer `Co-Authored-By`.

---

### Task 1: Formát správ

**Files:**
- Create: `tools/mapping/protocol.py`
- Create: `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kostra monitora so selftestom, ktorý zatiaľ padne**

`tools/mapping/frilens_monitor.py`:

```python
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


SELFTESTS = (check_protocol,)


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
    parser = argparse.ArgumentParser(description="Živý monitor mapovania FriLens v Rerune.")
    parser.add_argument("--selftest", action="store_true", help="overí logiku bez telefónu a okna")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Spustiť, musí padnúť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `ModuleNotFoundError: No module named 'protocol'`

- [ ] **Step 3: `protocol.py`**

```python
"""Wire format between FriLens (MonitorLink) and frilens_monitor.py.

Every message is one line of compact UTF-8 JSON ended by "\\n". A message that carries
binary data gives its length in "n"; exactly that many bytes follow the newline.
Binary numbers are little-endian.

  {"t":"pose","time":12.3,"p":[x,y,z],"q":[x,y,z,w],"tr":"Tracking","why":"None","ang":4.2}
  {"t":"snap","time":12.3,"p":[x,y,z],"q":[x,y,z,w]}
  {"t":"img","time":12.3,"n":<bytes>}       followed by a JPEG
  {"t":"points","time":12.3,"n":<bytes>}    followed by float32 x, y, z, repeated

time is seconds since the session log started, the same clock as time_s in the CSV.
p and q are Unity world space as the phone has it: left-handed, Y up. tr is ARCore's
tracking state, why its NotTrackingReason, ang the camera's angular speed in °/s.
A receiver ignores message types it does not know.
"""
import json

PORT = 47800
MAX_LINE = 64 * 1024
MAX_BLOB = 16 * 1024 * 1024


def encode(header, blob=b""):
    header = dict(header)
    if blob:
        header["n"] = len(blob)
    return json.dumps(header, separators=(",", ":")).encode("utf-8") + b"\n" + blob


class Reader:
    """Splits a byte stream into (header, blob) pairs, however TCP chops it."""

    def __init__(self):
        self._buffer = bytearray()

    def feed(self, data):
        self._buffer += data
        out = []
        while True:
            newline = self._buffer.find(b"\n")
            if newline < 0:
                if len(self._buffer) > MAX_LINE:
                    raise ValueError("hlavička bez konca riadku je pridlhá, prúd je rozbitý")
                return out
            header = json.loads(self._buffer[:newline])
            size = int(header.get("n", 0))
            if size < 0 or size > MAX_BLOB:
                raise ValueError(f"nezmyselná dĺžka dát: {size}")
            end = newline + 1 + size
            if len(self._buffer) < end:
                return out
            blob = bytes(self._buffer[newline + 1:end])
            del self._buffer[:end]
            out.append((header, blob))
```

- [ ] **Step 4: Spustiť, musí prejsť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: päť riadkov `ok`, na konci `5/5 kontrol prešlo`.

- [ ] **Step 5: Commit**

```powershell
git add tools/mapping/protocol.py tools/mapping/frilens_monitor.py
git commit -m "feat(mapping): formát správ medzi telefónom a monitorom"
```

---

### Task 2: Orientácia z Unity

Log ukladá `cam_yaw`, `cam_pitch`, `cam_roll` ako `transform.rotation.eulerAngles` (y, x, z).
Unity skladá Euler ako otočenie okolo Z, potom X, potom Y, teda `q = qY · qX · qZ`. Kvaternión
z Unity sa dá použiť priamo, lebo Rerun dostane súradnice `LEFT_HAND_Y_UP`, rovnaké ako Unity.

**Files:**
- Modify: `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kontroly**

Pridať pod `check_protocol`:

```python
def close(a, b, tolerance=1e-6):
    return all(abs(x - y) <= tolerance for x, y in zip(a, b))


def check_orientation(check):
    check("yaw 0° pozerá na +z", close(forward(euler_to_quat(0, 0, 0)), (0, 0, 1)))
    check("yaw 90° pozerá na +x", close(forward(euler_to_quat(90, 0, 0)), (1, 0, 0)))
    check("pitch 30° pozerá dolu", close(forward(euler_to_quat(0, 30, 0)), (0, -0.5, 0.8660254)))
    check("yaw 90° a pitch 30°", close(forward(euler_to_quat(90, 30, 0)), (0.8660254, -0.5, 0)))
    check("roll smer pohľadu nemení", close(forward(euler_to_quat(0, 0, 45)), (0, 0, 1)))
```

a rozšíriť `SELFTESTS = (check_protocol, check_orientation)`.

- [ ] **Step 2: Spustiť, musí padnúť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `CHYBA  check_orientation spadol: NameError(...'forward'...)`

- [ ] **Step 3: Implementácia**

Pridať nad sekciu selftestu:

```python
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
```

- [ ] **Step 4: Spustiť, musí prejsť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `10/10 kontrol prešlo`

- [ ] **Step 5: Commit**

```powershell
git add tools/mapping/frilens_monitor.py
git commit -m "feat(mapping): orientácia kamery z Unity pre monitor"
```

---

### Task 3: Mriežka pokrytia

**Files:**
- Create: `tools/mapping/view_coverage.py`
- Modify: `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kontroly**

V `frilens_monitor.py` pridať import pod `from protocol import …`:

```python
from view_coverage import COLORS, Coverage  # noqa: E402
```

a pod `check_orientation`:

```python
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
```

a `SELFTESTS = (check_protocol, check_orientation, check_coverage)`.

- [ ] **Step 2: Spustiť, musí padnúť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `ModuleNotFoundError: No module named 'view_coverage'`

- [ ] **Step 3: `view_coverage.py`**

```python
"""What the camera has seen of the floor plan, and from how many directions.

A map needs every surface photographed from several angles to triangulate it. Where
the phone stood says nothing about that; how many sides a spot was looked at from does.
Each snapshot's horizontal field of view is swept over a grid, and every cell inside it
remembers the direction of the ray that saw it, in eight 45° sectors.

Nothing stops a ray here, so the reach stands in for walls. At the faculty the walls of
the model will clip it.
"""
import math

import numpy as np

COLORS = {1: (220, 50, 47), 2: (230, 180, 30), 3: (60, 170, 80)}  # sectors seen -> RGB
EMPTY = (40, 40, 40)


class Coverage:
    def __init__(self, cell_m=0.5, sectors=8, reach_m=4.0, half_fov_deg=30.0):
        self.cell = cell_m
        self.sectors = sectors
        self.reach = reach_m
        self.half_fov = math.radians(half_fov_deg)
        self.masks = {}  # (ix, iz) -> bitmask of the sectors the cell was seen from

    def _key(self, x, z):
        return (math.floor(x / self.cell), math.floor(z / self.cell))

    def add_view(self, x, z, forward_x, forward_z):
        """One snapshot at (x, z) looking along (forward_x, forward_z) on the floor."""
        heading = math.atan2(forward_x, forward_z)
        n = math.ceil(self.reach / self.cell)
        cx, cz = self._key(x, z)
        for ix in range(cx - n, cx + n + 1):
            for iz in range(cz - n, cz + n + 1):
                dx = (ix + 0.5) * self.cell - x
                dz = (iz + 0.5) * self.cell - z
                distance = math.hypot(dx, dz)
                if distance > self.reach or distance < 1e-9:
                    continue
                bearing = math.atan2(dx, dz)
                off = (bearing - heading + math.pi) % (2 * math.pi) - math.pi
                if abs(off) > self.half_fov:
                    continue
                sector = int((bearing % (2 * math.pi)) / (2 * math.pi) * self.sectors) % self.sectors
                self.masks[(ix, iz)] = self.masks.get((ix, iz), 0) | (1 << sector)

    def seen(self, x, z):
        """How many different sectors the cell holding (x, z) was seen from."""
        return bin(self.masks.get(self._key(x, z), 0)).count("1")

    def image(self):
        """RGB picture of the grid with +z up, and the world (x, z) of its top-left corner."""
        if not self.masks:
            return np.zeros((1, 1, 3), np.uint8), (0.0, 0.0)
        xs = [k[0] for k in self.masks]
        zs = [k[1] for k in self.masks]
        x0, x1, z0, z1 = min(xs), max(xs), min(zs), max(zs)
        image = np.empty((z1 - z0 + 1, x1 - x0 + 1, 3), np.uint8)
        image[:] = EMPTY
        for (ix, iz), mask in self.masks.items():
            image[z1 - iz, ix - x0] = COLORS[min(bin(mask).count("1"), 3)]
        return image, (x0 * self.cell, (z1 + 1) * self.cell)

    def pixel(self, x, z, corner):
        """(column, row) of a world point in the image that came with this corner."""
        return ((x - corner[0]) / self.cell, (corner[1] - z) / self.cell)
```

- [ ] **Step 4: Spustiť, musí prejsť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `17/17 kontrol prešlo`

- [ ] **Step 5: Commit**

```powershell
git add tools/mapping/view_coverage.py tools/mapping/frilens_monitor.py
git commit -m "feat(mapping): mriežka pokrytia podľa smerov pohľadu"
```

---

### Task 4: Varovania

Prahy sú zo specu: skok nad 0,3 m medzi dvoma pózami (najviac 0,25 s od seba, aby sa výpadok
kábla nerátal ako skok), otáčanie nad 60°/s dlhšie než 1 s, ticho 2 s, ostrosť náhľadu pod
prahom najviac raz za 3 s.

**Files:**
- Modify: `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kontroly**

Pod `check_coverage`:

```python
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
```

a `SELFTESTS = (check_protocol, check_orientation, check_coverage, check_alerts)`.

- [ ] **Step 2: Spustiť, musí padnúť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `CHYBA  check_alerts spadol: NameError(...'Alerts'...)`

- [ ] **Step 3: Implementácia**

Pod `forward`:

```python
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
```

- [ ] **Step 4: Spustiť, musí prejsť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `30/30 kontrol prešlo`

- [ ] **Step 5: Commit**

```powershell
git add tools/mapping/frilens_monitor.py
git commit -m "feat(mapping): varovania monitora (skok, strata, otáčanie, ticho, rozmazanie)"
```

---

### Task 5: Kreslenie do Rerunu a prehrávanie logu

Dlhá trasa sa neposiela celá pri každej póze. `Chunked` ju delí na entity po 100 bodoch a znova
posiela len poslednú, takže 10 minút pri 10 Hz nevyrobí stovky MB.

V prehrávaní sa skoky neodhadujú z póz (log má 4 Hz a pri chôdzi by 0,3 m znamenalo falošný
skok). Berú sa z `jump_events()`, ktoré ich čítajú zo stĺpca `jumps`, teda tak, ako ich spočítala
appka. Straty sú v udalostiach `tracking-lost …`.

**Files:**
- Modify: `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kontrola**

Pod `check_alerts`:

```python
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
```

a `SELFTESTS = (check_protocol, check_orientation, check_coverage, check_alerts, check_replay)`.

- [ ] **Step 2: Spustiť, musí padnúť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `CHYBA  check_replay spadol: NameError(...'Scene'...)`

- [ ] **Step 3: Implementácia**

Pod triedu `Alerts`:

```python
# --- drawing -----------------------------------------------------------------------

TIMELINE = "telefon"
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
            rr.spawn(connect=False)
            sinks.append(rr.GrpcSink())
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
```

- [ ] **Step 4: Spustiť, musí prejsť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `35/35 kontrol prešlo` (riadky `WARN` a `ERROR` z prehrávania sa vypíšu tiež, to je
v poriadku).

- [ ] **Step 5: Príkaz `replay` v CLI**

V `main` za `parser.add_argument("--selftest", …)`:

```python
    sub = parser.add_subparsers(dest="command")
    play = sub.add_parser("replay", help="prehrá starý log FriLens")
    play.add_argument("log")
    play.add_argument("--rrd", help="kam uložiť záznam (predvolene vedľa logu)")
```

a za `if args.selftest: return selftest()`:

```python
    if args.command == "replay":
        rrd = args.rrd or os.path.splitext(args.log)[0] + ".rrd"
        scene = Scene(rrd_path=rrd)
        drawn = replay(args.log, scene)
        scene.close()
        print(f"{drawn} riadkov, záznam {rrd}")
        return 0
```

- [ ] **Step 6: Overiť na októbrovom behu**

Run: `PY tools\mapping\frilens_monitor.py replay "$env:USERPROFILE\Documents\Robin\unity\frilens\logs\frilens-20261003-134724.csv"`

Expected: otvorí sa Rerun Viewer s rozložením 3D a pravým stĺpcom (pokrytie, kamera, varovania,
čísla). V 3D je modrá trasa a telefón ako kamera, ktorá pri posúvaní časovej osi `telefon` ide
po trase. Vo varovaniach sú udalosti `aligned …` a `realign-requested`. Konzola vypíše
`1164 riadkov, záznam …\frilens-20261003-134724.rrd`; presný počet môže byť o pár nižší, ak
niektorý riadok nemá pózu. Pokrytie a kamera ostávajú prázdne, starý log snímky nemá.

To isté pustiť na `frilens-20261003-131810.csv`. Má ukázať skoky ako `WARN`, ak ich beh mal.

- [ ] **Step 7: Commit**

```powershell
git add tools/mapping/frilens_monitor.py
git commit -m "feat(mapping): kreslenie do Rerunu a prehrávanie logu FriLens"
```

Súbory `.rrd` vedľa logov sú mimo repa a necommitujú sa.

---

### Task 6: Živý príjem a falošný telefón

`serve` drží `adb reverse` každé 3 s, kým čaká, lebo po vytrhnutí kábla presmerovanie zmizne.
`demo` sa tvári ako telefón: kruh s polomerom 2 m, pohľad von a mierne dolu, skok o 0,8 m
v 15. sekunde a strata sledovania od 25. do 27. sekundy.

**Files:**
- Modify: `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kontrola**

Pod `check_replay`:

```python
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
```

a `SELFTESTS = (check_protocol, check_orientation, check_coverage, check_alerts, check_replay,
check_live)`.

- [ ] **Step 2: Spustiť, musí padnúť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `CHYBA  check_live spadol: NameError(...'listen'...)`

- [ ] **Step 3: Implementácia**

Pod `replay`:

```python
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
```

- [ ] **Step 4: Spustiť, musí prejsť**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `40/40 kontrol prešlo`

- [ ] **Step 5: Príkazy `live` a `demo` v CLI**

V `main` za parser pre `replay`:

```python
    live = sub.add_parser("live", help="prijíma dáta z telefónu cez kábel")
    live.add_argument("--port", type=int, default=PORT)
    live.add_argument("--rrd", help="kam uložiť záznam (predvolene k logom)")
    live.add_argument("--blur", type=float, default=50.0, help="prah ostrosti náhľadu")
    fake = sub.add_parser("demo", help="tvári sa ako telefón, na skúšku bez telefónu")
    fake.add_argument("--port", type=int, default=PORT)
    fake.add_argument("--seconds", type=float, default=40.0)
```

a za vetvu `replay`:

```python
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
```

- [ ] **Step 6: Overiť naživo s falošným telefónom**

V jednej karte terminálu: `PY tools\mapping\frilens_monitor.py live`
Expected: otvorí sa viewer a v konzole je `telefón cez adb nevidno: …` (telefón nie je
pripojený, to je v poriadku).

V druhej karte: `PY tools\mapping\frilens_monitor.py demo`
Expected počas 40 s vo vieweri:
- v 3D kruh s telefónom, bielymi bodmi snímok a sivými bodmi „ARCore“,
- v pokrytí sa mriežka zafarbuje, za kruhom, kam sa pozerá, aspoň žltá,
- v kamere šum,
- vo varovaniach `skok 0.80 m` okolo 15 s, `strata sledovania (InsufficientFeatures)` pri 25 s,
  `sledovanie beží po 2.0 s` pri 27 s, `spojenie s telefónom skončilo` na konci,
- v číslach rastie `snimky` a je vidieť `ostrost`.

Monitor ukončiť `Ctrl+C`, konzola vypíše cestu k `.rrd`.

- [ ] **Step 7: Commit**

```powershell
git add tools/mapping/frilens_monitor.py
git commit -m "feat(mapping): živý príjem z telefónu a falošný telefón na skúšku"
```

---

### Task 7: Dokumentácia

**Files:**
- Modify: `tools/mapping/README.md`

- [ ] **Step 1: Sekcia o monitore**

V `tools/mapping/README.md` nahradiť odsek „Zatiaľ je tu len príprava notebooku. …“ vetou
„Zatiaľ je tu príprava notebooku a monitor. Mapovací režim v appke a výpočet mapy pribudnú.“
a pred sekciu `## Spojenie s telefónom` vložiť:

````markdown
## Monitor

Kreslí mapovací prechod v Rerune: trasu, body ARCore, pokrytie podľa toho, z koľkých smerov
bolo miesto vidieť, náhľad kamery a varovania. Čo presne a prečo, je v
[návrhu domáceho testu](../../docs/2026-12-12-navrh-domaceho-testu-mapovania.md#monitor).

```powershell
$py = "$env:USERPROFILE\frilens-venv\Scripts\python.exe"
& $py tools\mapping\frilens_monitor.py --selftest     # logika bez telefónu a bez okna
& $py tools\mapping\frilens_monitor.py replay <log.csv>   # starý log FriLens
& $py tools\mapping\frilens_monitor.py live           # telefón na kábli
& $py tools\mapping\frilens_monitor.py demo           # v druhom okne: falošný telefón pre live
```

`live` počúva na `127.0.0.1:47800` a každé 3 s obnovuje `adb reverse`, takže kábel sa dá
vytiahnuť a zapojiť znova. Záznam ide do `Documents\Robin\unity\frilens\logs\monitor-….rrd`,
pri `replay` vedľa logu. Formát správ z telefónu je opísaný v
[`protocol.py`](protocol.py).

| varovanie | kedy |
|---|---|
| strata sledovania | ARCore nehlási `Tracking` |
| skok | póza sa medzi dvoma správami (≤ 0,25 s) posunie o viac než 0,3 m |
| rýchle otáčanie | nad 60°/s dlhšie než 1 s |
| rozmazané | ostrosť náhľadu pod `--blur` (predvolene 50, nastaviť podľa prvého behu) |
| kábel | 2 s bez dát |
````

- [ ] **Step 2: Celý selftest naposledy**

Run: `PY tools\mapping\frilens_monitor.py --selftest`
Expected: `40/40 kontrol prešlo`

- [ ] **Step 3: Commit**

```powershell
git add tools/mapping/README.md
git commit -m "docs(mapping): ako sa spúšťa monitor"
```

- [ ] **Step 4: Board**

```powershell
py C:/Users/robob/.claude/plan.py move "Monitor mapovania v Rerune" --stav Hotové
```

---

## Čo tento plán nerobí

- `MappingCapture` a `MonitorLink` vo FriLens: plán 2, bude potrebovať Unity a protokol
  z `protocol.py`.
- `frilens_map.py`: plán 3.
- Orezávanie pokrytia stenami modelu: až pri príprave fakulty.

## Odchýlky pri implementácii (2026-12-12)

- `main()` na začiatku prepína `stdout` a `stderr` na UTF-8 ako `frilens_eval.py`. Výstup
  presmerovaný do rúry inak padal na slovenských znakoch (cp1252).
- Viewer beží na porte **9877**: predvolený 9876 má na `127.0.0.1` obsadený MCP doplnok Blendera,
  takže klient sa rozprával s Blenderom a viewer nedostal nič (`h2 protocol error`).
- `rr.spawn` dostáva cestu k `rerun.exe` vedľa Pythonu z prostredia, lebo v termináli nie je
  prostredie aktivované a `rerun` na PATH nie je.
- Overenie vieweru obrazom nebolo možné (Rerun nie je medzi aplikáciami pre snímky obrazovky).
  Overené cez `rerun rrd verify` a obsah záznamov z `replay` aj `live` s `demo`.

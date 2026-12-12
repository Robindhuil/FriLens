# Plán implementácie: výpočet mapy a lokalizácia (`frilens_map.py`)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Cieľ:** `tools/mapping/frilens_map.py build` spočíta z mapovacieho prechodu mapu (hloc +
COLMAP), nasadí ju na pózy ARCore a napíše správu. `localize` nájde snímky iného prechodu
v mape a zmeria úspešnosť a chybu podľa kritérií specu.

**Architektúra:** Jeden súbor. Čistá matematika (prevod súradníc, Umeyama, fit so štyrmi
stupňami voľnosti, otočenie kamery) je testovaná `--selftest` bez hloc. Volania hloc sú
v dvoch funkciách: `run_sfm` (príznaky, páry, párovanie, rekonštrukcia) a `locate` (príznaky
dotazov, páry, párovanie, PnP). `--smoke` ich pustí na vzorke `sacre_coeur`, ktorá prišla
s hloc, aby sa API overilo na skutočných obrázkoch ešte pred telefónom.

**Technológie:** Python 3.12 v `%USERPROFILE%\frilens-venv`, hloc 1.5 (SuperPoint `superpoint_aachen`,
NetVLAD, LightGlue `superpoint+lightglue`, `reconstruction.main`, `localize_sfm.QueryLocalizer`
a `pose_from_cluster`), pycolmap 4.2.1, numpy, scipy (`cKDTree`), OpenCV, Rerun 0.46.1.

**Spec:** [návrh domáceho testu](2026-12-12-navrh-domaceho-testu-mapovania.md), časti *Mapa*,
*Lokalizácia*, *Kritériá*. Formát prechodu je z [plánu 2](2026-12-12-plan-mapovacieho-rezimu.md).

---

## Súradnice

FriLens zapisuje pózu Unity: ľavotočivá sústava, Y hore, kamera pozerá po +Z. COLMAP je
pravotočivý, kamera pozerá po +Z a Y ide dolu. Preklopenie osi Y, `S = diag(1, −1, 1)`, robí
z jedného druhé pre svet aj pre kameru naraz:

- stred kamery `c = S · p`,
- otočenie svet ← kamera `R = S · R_unity · S` (zostane vlastná rotácia, det = +1).

JPEG je ale v orientácii senzora, nie obrazovky (appka je na výšku, senzor na šírku). Obraz sa
od kamery Unity líši pevným otočením okolo optickej osi. **`build` ho meria, nepredpokladá:**
`R_obraz ≈ R_arcore · offset` pre každú snímku, `offset` je priemer cez všetky. Správa vypíše
`camera_roll_deg`. Má vyjsť blízko násobku 90°, inak snímky a pózy nesedia (zlá transformácia
obrazu alebo oneskorená póza).

Nasadenie mapy na ARCore preto berie **len stredy kamier** (Umeyama s mierkou, raz orezané
o odľahlé body nad 3× medián). Stred od otočenia obrazu nezávisí.

Páry podľa pózy berú smer pohľadu z +Z Unity, čo tiež od otočenia obrazu nezávisí.

## Súbory

| súbor | čo |
|---|---|
| `tools/mapping/frilens_map.py` (nový) | `build`, `localize`, `--selftest`, `--smoke` |
| `tools/mapping/README.md` | sekcia o výpočte mapy |

Výstupy:

```
logs/frilens-…-map1/                 ← prechod z telefónu
logs/frilens-…-map1-hloc/            ← build
  features.h5 global.h5 pairs.txt matches.h5 sfm/
  alignment.json report.md report.json plan.png map.rrd
  localize-frilens-…-map2/            ← localize
    features.h5 global.h5 pairs.txt matches.h5 results.csv report.md report.json
```

Príkazy: `PY` = `& "$env:USERPROFILE\frilens-venv\Scripts\python.exe"`.

Commity bez traileru `Co-Authored-By`.

---

### Task 1: Matematika a selftest

**Files:**
- Create: `tools/mapping/frilens_map.py`

- [ ] **Step 1: Kostra so selftestom, ktorý padne**

```python
#!/usr/bin/env python3
"""A map from a FriLens mapping pass, and localisation of another pass in it (hloc + COLMAP).

    python tools/mapping/frilens_map.py build    <logs>/frilens-20261215-183000-map1
    python tools/mapping/frilens_map.py localize <logs>/frilens-20261215-183000-map1-hloc <logs>/frilens-20261215-183000-map2
    python tools/mapping/frilens_map.py --selftest
    python tools/mapping/frilens_map.py --smoke

build writes <pass>-hloc/ next to the pass; localize writes <map>/localize-<pass>/. What the
numbers mean and the limits they are judged by: docs/2026-12-12-navrh-domaceho-testu-mapovania.md.

Coordinates. FriLens logs Unity poses: left-handed, Y up, the camera looking along +Z. COLMAP
is right-handed, the camera looking along +Z with Y down. Flipping Y (S) turns one into the
other for the world and the camera alike. The JPEG is in the sensor's orientation, not the
screen's, so the image camera differs from the Unity camera by a fixed roll; build measures
it (camera_roll_deg) instead of assuming it, and aligns the map by camera centres only.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(1, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # after tools/mapping
from frilens_eval import loss_episodes, read_log  # noqa: E402  (tools/frilens_eval.py)

S = np.diag([1.0, -1.0, 1.0])


# --- selftest ----------------------------------------------------------------------


def check_math(check):
    rng = np.random.default_rng(1)

    # A Unity camera at (1, 0, 2) turned 90° to look along +X; a point 2 m ahead and 1 m up.
    c, R = unity_to_colmap((1.0, 0.0, 2.0), (0.0, math.sin(math.pi / 4), 0.0, math.cos(math.pi / 4)))
    ahead = R.T @ (S @ np.array([3.0, 0.0, 2.0]) - c)
    above = R.T @ (S @ np.array([3.0, 1.0, 2.0]) - c)
    check("prevod: bod pred kamerou má hĺbku +2 m", np.allclose(ahead, [0, 0, 2], atol=1e-9))
    check("prevod: bod nad kamerou má y < 0 (COLMAP dolu)", np.allclose(above, [0, -1, 2], atol=1e-9))
    check("prevod: rotácia ostane vlastná", abs(np.linalg.det(R) - 1) < 1e-9)

    src = rng.normal(size=(50, 3))
    true_R = rotation(rng)
    dst = 1.7 * src @ true_R.T + [0.3, -2.0, 5.0]
    s, R, t = umeyama(src, dst)
    check("Umeyama: mierka", abs(s - 1.7) < 1e-9)
    check("Umeyama: rotácia", np.allclose(R, true_R, atol=1e-9))
    check("Umeyama: posun", np.allclose(t, [0.3, -2.0, 5.0], atol=1e-9))

    dst_outliers = dst.copy()
    dst_outliers[:5] += 3.0
    s, R, t, residuals = align(src, dst_outliers)
    check("zarovnanie: odľahlé body neťahajú mierku", abs(s - 1.7) < 1e-6)
    check("zarovnanie: zvyšky odľahlých bodov sú veľké", residuals[:5].min() > 1.0)

    yaw = math.radians(37.0)
    Ry = np.array([[math.cos(yaw), 0, math.sin(yaw)], [0, 1, 0], [-math.sin(yaw), 0, math.cos(yaw)]])
    pts = rng.uniform(-5, 5, size=(40, 3))
    moved = pts @ Ry.T + [1.0, 0.2, -3.0]
    moved[:12] += rng.uniform(1, 3, size=(12, 3))  # 30 % wrong localisations
    R4, t4, inliers = ransac_yaw(pts, moved)
    check("4DoF: kurz", rotation_angle(R4, Ry) < 1e-4)
    check("4DoF: posun", np.allclose(t4, [1.0, 0.2, -3.0], atol=1e-6))
    check("4DoF: odľahlé body vyradené", not inliers[:12].any() and inliers[12:].all())

    roll = math.radians(-90.0)
    true_offset = np.array([[math.cos(roll), -math.sin(roll), 0], [math.sin(roll), math.cos(roll), 0], [0, 0, 1]])
    arcore = [rotation(rng) for _ in range(30)]
    image = [a @ true_offset @ small_rotation(rng, 0.5) for a in arcore]
    offset = camera_offset(arcore, image)
    check("otočenie kamery: roll −90°", abs(roll_degrees(offset) + 90.0) < 0.5)

    check("štatistika: medián a 90. percentil", stats([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]) == (5.5, 9.1))


def rotation(rng):
    q = rng.normal(size=4)
    q /= np.linalg.norm(q)
    return quat_to_matrix(q)


def small_rotation(rng, degrees):
    axis = rng.normal(size=3)
    axis /= np.linalg.norm(axis)
    angle = math.radians(degrees) * rng.uniform(-1, 1)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + math.sin(angle) * k + (1 - math.cos(angle)) * k @ k


SELFTESTS = (check_math,)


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

    parser = argparse.ArgumentParser(description="Mapa z mapovacieho prechodu FriLens a lokalizácia v nej.")
    parser.add_argument("--selftest", action="store_true", help="overí matematiku bez hloc")
    parser.add_argument("--smoke", action="store_true", help="pustí hloc na vzorke sacre_coeur")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Spustiť, musí padnúť**

Run: `PY tools\mapping\frilens_map.py --selftest`
Expected: `CHYBA  check_math spadol: NameError(...'unity_to_colmap'...)`, `0/1 kontrol prešlo`.

- [ ] **Step 3: Matematika**

Nad sekciu selftestu:

```python
# --- math --------------------------------------------------------------------------


def quat_to_matrix(q):
    """(x, y, z, w) to a rotation matrix acting on column vectors."""
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def unity_to_colmap(p, q):
    """Camera centre and world_from_camera rotation of a Unity pose, in COLMAP axes."""
    return S @ np.asarray(p, float), S @ quat_to_matrix(q) @ S


def umeyama(src, dst, scale=True):
    """dst ≈ s · R · src + t in the least-squares sense (Umeyama 1991). Returns (s, R, t)."""
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    mu_s, mu_d = src.mean(0), dst.mean(0)
    a, b = src - mu_s, dst - mu_d
    U, D, Vt = np.linalg.svd(b.T @ a / len(src))
    E = np.eye(src.shape[1])
    if np.linalg.det(U) * np.linalg.det(Vt) < 0:
        E[-1, -1] = -1.0
    R = U @ E @ Vt
    s = float((D * np.diag(E)).sum() / ((a ** 2).sum() / len(src))) if scale else 1.0
    return s, R, mu_d - s * R @ mu_s


def align(src, dst):
    """Umeyama, refitted once without the points that missed by over 3× the median."""
    s, R, t = umeyama(src, dst)
    residuals = np.linalg.norm(s * src @ R.T + t - dst, axis=1)
    keep = residuals <= max(3 * float(np.median(residuals)), 0.05)
    if keep.sum() >= 3:
        s, R, t = umeyama(src[keep], dst[keep])
        residuals = np.linalg.norm(s * src @ R.T + t - dst, axis=1)
    return s, R, t, residuals


def fit_yaw(src, dst):
    """dst ≈ R · src + t with R a turn about the vertical Y: 2D Umeyama on (x, z), offset in y."""
    _, R2, t2 = umeyama(src[:, [0, 2]], dst[:, [0, 2]], scale=False)
    R = np.array([[R2[0, 0], 0, R2[0, 1]], [0, 1, 0], [R2[1, 0], 0, R2[1, 1]]])
    t = np.array([t2[0], float((dst[:, 1] - src[:, 1]).mean()), t2[1]])
    return R, t


def ransac_yaw(src, dst, threshold=0.25, iterations=500, seed=0):
    """fit_yaw robust to wrong localisations. Returns (R, t, inlier mask)."""
    src, dst = np.asarray(src, float), np.asarray(dst, float)
    rng = np.random.default_rng(seed)
    best = None
    for _ in range(iterations):
        pick = rng.choice(len(src), 2, replace=False)
        R, t = fit_yaw(src[pick], dst[pick])
        inliers = np.linalg.norm(src @ R.T + t - dst, axis=1) < threshold
        if best is None or inliers.sum() > best.sum():
            best = inliers
    R, t = fit_yaw(src[best], dst[best])
    inliers = np.linalg.norm(src @ R.T + t - dst, axis=1) < threshold
    return R, t, inliers


def camera_offset(arcore, image):
    """The fixed rotation with image_R ≈ arcore_R · offset, averaged over frames (SVD)."""
    M = sum(a.T @ b for a, b in zip(arcore, image))
    U, _, Vt = np.linalg.svd(M)
    D = np.diag([1.0, 1.0, float(np.sign(np.linalg.det(U @ Vt)))])
    return U @ D @ Vt


def roll_degrees(offset):
    """Turn of the offset about the optical axis."""
    return math.degrees(math.atan2(offset[1, 0], offset[0, 0]))


def rotation_angle(a, b):
    """Angle between two rotation matrices, in degrees."""
    return math.degrees(math.acos(max(-1.0, min(1.0, (np.trace(a.T @ b) - 1) / 2))))


def stats(values):
    """(median, 90th percentile), or (nan, nan) for nothing."""
    if len(values) == 0:
        return (float("nan"), float("nan"))
    return (round(float(np.median(values)), 6), round(float(np.percentile(values, 90)), 6))
```

- [ ] **Step 4: Spustiť, musí prejsť**

Run: `PY tools\mapping\frilens_map.py --selftest`
Expected: `13/13 kontrol prešlo`

- [ ] **Step 5: Commit**

```powershell
git add tools/mapping/frilens_map.py
git commit -m "feat(mapping): matematika výpočtu mapy (prevod z Unity, Umeyama, 4DoF, otočenie kamery)"
```

---

### Task 2: Čítanie prechodu a páry podľa pózy

**Files:**
- Modify: `tools/mapping/frilens_map.py`

- [ ] **Step 1: Kontrola**

Pod `check_math`:

```python
FRAMES_HEADER = "idx,time_s,file,tracking,px,py,pz,qx,qy,qz,qw,fx,fy,cx,cy,w,h,ang_speed_dps"


def write_pass(folder, poses):
    """A fake pass: one row and one empty JPEG per (position, yaw in degrees)."""
    folder.mkdir(parents=True)
    rows = [FRAMES_HEADER]
    for i, (p, yaw) in enumerate(poses):
        half = math.radians(yaw) / 2
        rows.append(f"{i},{i * 0.5:.3f},{i:05d}.jpg,Tracking,{p[0]},{p[1]},{p[2]},"
                    f"0,{math.sin(half):.6f},0,{math.cos(half):.6f},1500,1500,960,540,1920,1080,5.0")
        (folder / f"{i:05d}.jpg").write_bytes(b"")
    (folder / "frames.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (folder / "capture.json").write_text('{"screen_orientation": "Portrait"}', encoding="utf-8")


def check_pass(check):
    root = Path(tempfile.mkdtemp(prefix="frilens-map-"))
    folder = root / "frilens-20990101-000000-map1"
    write_pass(folder, [((0.3 * i, 1.4, 0.0), 0.0) for i in range(6)] + [((0.0, 1.4, 0.0), 180.0)])
    p = read_pass(folder)
    check("prechod: mená s priečinkom", p.names[0] == "frilens-20990101-000000-map1/00000.jpg")
    check("prechod: stred v osiach COLMAP (y preklopené)", np.allclose(p.centers[1], [0.3, -1.4, 0.0]))
    check("prechod: intrinziky a rozlíšenie", p.intrinsics == (1500.0, 1500.0, 960.0, 540.0)
          and (p.width, p.height) == (1920, 1080))
    check("prechod: relácia podľa mena logu", p.session == "frilens-20990101-000000")
    pairs = pairs_from_poses(p.names, p.centers, p.forwards, k=2)
    check("páry: susedia po 0,3 m", ("frilens-20990101-000000-map1/00001.jpg",
                                     "frilens-20990101-000000-map1/00002.jpg") in pairs)
    check("páry: nie s kamerou otočenou dozadu",
          not any("00006.jpg" in a or "00006.jpg" in b for a, b in pairs))
```

a `SELFTESTS = (check_math, check_pass)`.

- [ ] **Step 2: Spustiť, musí padnúť**

Run: `PY tools\mapping\frilens_map.py --selftest`
Expected: `CHYBA  check_pass spadol: NameError(...'read_pass'...)`

- [ ] **Step 3: Implementácia**

Pod sekciu `math`:

```python
# --- passes ------------------------------------------------------------------------


@dataclass
class Pass:
    folder: Path
    names: list            # "<pass folder>/<file>", relative to folder.parent
    times: np.ndarray
    centers: np.ndarray    # COLMAP axes
    rotations: list        # world_from_camera of the Unity camera, COLMAP axes
    forwards: np.ndarray   # where the camera looked, COLMAP axes
    intrinsics: tuple      # fx, fy, cx, cy of the first snapshot
    width: int
    height: int
    info: dict

    @property
    def session(self):
        """The session log's stem: passes with the same one share ARCore's coordinates."""
        return self.folder.name.rsplit("-map", 1)[0]


def read_pass(folder):
    folder = Path(folder)
    with open(folder / "frames.csv", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if (folder / r["file"]).exists()]
    if not rows:
        raise ValueError(f"{folder}: frames.csv nemá ani jednu snímku, ktorá by na disku existovala")

    names, times, centers, rotations = [], [], [], []
    for r in rows:
        c, R = unity_to_colmap([float(r[k]) for k in ("px", "py", "pz")],
                               [float(r[k]) for k in ("qx", "qy", "qz", "qw")])
        names.append(f"{folder.name}/{r['file']}")
        times.append(float(r["time_s"]))
        centers.append(c)
        rotations.append(R)

    first = rows[0]
    info_path = folder / "capture.json"
    return Pass(
        folder=folder, names=names, times=np.array(times), centers=np.array(centers),
        rotations=rotations, forwards=np.array([R[:, 2] for R in rotations]),
        intrinsics=tuple(float(first[k]) for k in ("fx", "fy", "cx", "cy")),
        width=int(first["w"]), height=int(first["h"]),
        info=json.loads(info_path.read_text(encoding="utf-8")) if info_path.exists() else {},
    )


def pairs_from_poses(names, centers, forwards, k=20):
    """The k nearest snapshots by position that look roughly the same way (under 90° apart)."""
    from scipy.spatial import cKDTree

    tree = cKDTree(centers)
    _, near = tree.query(centers, k=min(len(names), 3 * k + 1))
    pairs = set()
    for i, row in enumerate(np.atleast_2d(near)):
        kept = [j for j in row if j != i and forwards[i] @ forwards[j] > 0][:k]
        for j in kept:
            pairs.add(tuple(sorted((names[i], names[j]))))
    return pairs
```

- [ ] **Step 4: Spustiť, musí prejsť**

Run: `PY tools\mapping\frilens_map.py --selftest`
Expected: `19/19 kontrol prešlo`

- [ ] **Step 5: Commit**

```powershell
git add tools/mapping/frilens_map.py
git commit -m "feat(mapping): čítanie mapovacieho prechodu a páry snímok podľa pózy"
```

---

### Task 3: Volania hloc a skúška na vzorke

`run_sfm` a `locate` sú jediné miesta, ktoré volajú hloc. `--smoke` ich pustí na desiatich
fotkách `sacre_coeur`, ktoré prišli s hloc. Prvé spustenie stiahne váhy NetVLAD (asi 0,5 GB)
a LightGlue; ďalšie už nie.

**Files:**
- Modify: `tools/mapping/frilens_map.py`

- [ ] **Step 1: Implementácia**

Pod sekciu `passes`:

```python
# --- hloc --------------------------------------------------------------------------


def confs():
    from hloc import extract_features, match_features

    return (extract_features.confs["superpoint_aachen"], extract_features.confs["netvlad"],
            match_features.confs["superpoint+lightglue"])


def read_pairs(path):
    with open(path, encoding="utf-8") as handle:
        return {tuple(sorted(line.split())) for line in handle if line.strip()}


def run_sfm(root, names, work, intrinsics=None, extra_pairs=(), single_camera=True):
    """Features, pairs (retrieval + extra_pairs), matching and incremental SfM.

    single_camera: one phone, one camera configuration, so COLMAP refines one set of
    intrinsics for all snapshots. Returns (model or None, number of pieces the map fell into)."""
    import pycolmap
    from hloc import extract_features, match_features, pairs_from_retrieval, reconstruction

    local, global_, matcher = confs()
    work.mkdir(parents=True, exist_ok=True)
    features = extract_features.main(local, root, image_list=names, feature_path=work / "features.h5")
    descriptors = extract_features.main(global_, root, image_list=names, feature_path=work / "global.h5")
    pairs_from_retrieval.main(descriptors, work / "pairs-retrieval.txt",
                              num_matched=min(10, len(names) - 1))
    pairs = read_pairs(work / "pairs-retrieval.txt") | set(extra_pairs)
    (work / "pairs.txt").write_text("".join(f"{a} {b}\n" for a, b in sorted(pairs)), encoding="utf-8")
    matches = match_features.main(matcher, work / "pairs.txt", features=features,
                                  matches=work / "matches.h5")

    options = {}
    if intrinsics and intrinsics[0] > 0:
        fx, fy, cx, cy = intrinsics
        options = {"camera_model": "OPENCV", "camera_params": f"{fx},{fy},{cx},{cy},0,0,0,0"}
    model = reconstruction.main(work / "sfm", root, work / "pairs.txt", features, matches,
                                camera_mode=pycolmap.CameraMode.SINGLE if single_camera
                                else pycolmap.CameraMode.AUTO, image_list=names,
                                image_options=options)
    models = work / "sfm" / "models"
    pieces = sum(1 for d in models.iterdir() if d.is_dir()) if models.exists() else 0
    return model, pieces


def locate(model, map_work, root, names, camera, out, ransac_px=12):
    """Finds each image in the map. Returns {name: (cam_from_world or None, inliers)}.

    camera: one pycolmap.Camera for all, or a dict name -> camera."""
    from hloc import extract_features, match_features, pairs_from_retrieval
    from hloc.localize_sfm import QueryLocalizer, pose_from_cluster
    from hloc.utils.parsers import parse_retrieval

    local, global_, matcher = confs()
    out.mkdir(parents=True, exist_ok=True)
    features = extract_features.main(local, root, image_list=names, feature_path=out / "features.h5")
    descriptors = extract_features.main(global_, root, image_list=names, feature_path=out / "global.h5")
    pairs_from_retrieval.main(descriptors, out / "pairs.txt", num_matched=10,
                              db_descriptors=map_work / "global.h5")
    matches = match_features.main(matcher, out / "pairs.txt", features=features,
                                  matches=out / "matches.h5", features_ref=map_work / "features.h5")

    retrieval = parse_retrieval(out / "pairs.txt")
    ids = {image.name: image_id for image_id, image in model.images.items() if image.has_pose}
    localizer = QueryLocalizer(model, {"estimation": {"ransac": {"max_error": ransac_px}}})
    found = {}
    for name in names:
        db = [ids[n] for n in retrieval.get(name, []) if n in ids]
        cam = camera[name] if isinstance(camera, dict) else camera
        ret = pose_from_cluster(localizer, name, cam, db, features, matches)[0] if db else None
        found[name] = (ret["cam_from_world"], int(ret["num_inliers"])) if ret else (None, 0)
    return found


def smoke():
    """hloc end to end on the sample it ships with: the API, the GPU and the weights."""
    root = Path.home() / "hloc" / "datasets" / "sacre_coeur"
    names = sorted(f"mapping/{p.name}" for p in (root / "mapping").glob("*.jpg"))
    if not names:
        print(f"vzorka nie je v {root}; setup.ps1 klonuje hloc do %USERPROFILE%\\hloc")
        return 1
    work = Path(tempfile.mkdtemp(prefix="frilens-map-smoke-"))
    started = time.time()
    # Photographs from different cameras: one set of intrinsics each, not one for all.
    model, pieces = run_sfm(root, names, work, single_camera=False)
    if model is None:
        print("CHYBA  rekonštrukcia nevrátila mapu")
        return 1
    cameras = {image.name: image.camera for image in model.images.values() if image.has_pose}
    queries = [n for n in names if n in cameras][:3]
    found = locate(model, work, root, queries, cameras, work / "localize")
    located = sum(1 for pose, inliers in found.values() if pose is not None and inliers >= 50)
    print(f"mapa: {model.num_reg_images()}/{len(names)} snímok, {pieces} kus(y), "
          f"{model.num_points3D()} bodov, reprojekcia {model.compute_mean_reprojection_error():.2f} px")
    print(f"lokalizácia: {located}/3 snímok s aspoň 50 inliermi")
    print(f"čas {time.time() - started:.0f} s, výstup {work}")
    ok = model.num_reg_images() >= 8 and located == 3
    print("smoke prešiel" if ok else "CHYBA  smoke neprešiel")
    return 0 if ok else 1
```

a do `main` za `if args.selftest: return selftest()`:

```python
    if args.smoke:
        return smoke()
```

- [ ] **Step 2: Selftest stále prechádza**

Run: `PY tools\mapping\frilens_map.py --selftest`
Expected: `19/19 kontrol prešlo`

- [ ] **Step 3: Skúška na vzorke**

Run: `PY tools\mapping\frilens_map.py --smoke` (prvýkrát niekoľko minút kvôli sťahovaniu váh)
Expected: `mapa: 10/10 snímok` (najmenej 8), `lokalizácia: 3/3`, `smoke prešiel`.

- [ ] **Step 4: Commit**

```powershell
git add tools/mapping/frilens_map.py
git commit -m "feat(mapping): volania hloc (mapa, lokalizácia) a skúška na vzorke sacre_coeur"
```

---

### Task 4: `build`

**Files:**
- Modify: `tools/mapping/frilens_map.py`

- [ ] **Step 1: Implementácia**

Pod `smoke`:

```python
# --- build -------------------------------------------------------------------------

LIMITS_BUILD = {"registered": 0.90, "pieces": 1, "reprojection_px": 1.5, "minutes": 30.0}


def build(folder, out=None):
    started = time.time()
    p = read_pass(folder)
    work = Path(out) if out else p.folder.parent / f"{p.folder.name}-hloc"
    print(f"{len(p.names)} snímok z {p.folder.name}, výstup {work}", flush=True)

    model, pieces = run_sfm(p.folder.parent, p.names, work, p.intrinsics,
                            pairs_from_poses(p.names, p.centers, p.forwards))
    if model is None or model.num_reg_images() < 3:
        print("CHYBA  z prechodu nevznikla mapa (menej než 3 zaradené snímky)")
        return 1

    index = {name: i for i, name in enumerate(p.names)}
    images = [model.images[i] for i in model.reg_image_ids()]
    rows = [index[image.name] for image in images]
    sfm_centers = np.array([image.projection_center() for image in images])
    s, R, t, residuals = align(sfm_centers, p.centers[rows])
    image_rotations = [R @ image.cam_from_world().rotation.matrix().T for image in images]
    offset = camera_offset([p.rotations[i] for i in rows], image_rotations)
    roll = roll_degrees(offset)
    tilt = rotation_angle(offset, np.array([[math.cos(math.radians(roll)), -math.sin(math.radians(roll)), 0],
                                            [math.sin(math.radians(roll)), math.cos(math.radians(roll)), 0],
                                            [0, 0, 1]]))
    alignment = {
        "map_pass": p.folder.name, "session": p.session, "images_root": str(p.folder.parent),
        "scale": s, "rotation": R.tolist(), "translation": t.tolist(),
        "camera_offset": offset.tolist(), "camera_roll_deg": roll, "camera_tilt_deg": tilt,
    }
    (work / "alignment.json").write_text(json.dumps(alignment, indent=2), encoding="utf-8")

    registered = len(images) / len(p.names)
    reprojection = model.compute_mean_reprojection_error()
    minutes = (time.time() - started) / 60
    median, p90 = stats(residuals)
    near_quarter = abs(roll / 90 - round(roll / 90)) * 90
    checks = [
        ("snímok v mape", f"{len(images)}/{len(p.names)} ({registered:.0%})", "≥ 90 %",
         registered >= LIMITS_BUILD["registered"]),
        ("kusov mapy", str(pieces), "1", pieces == LIMITS_BUILD["pieces"]),
        ("reprojekčná chyba", f"{reprojection:.2f} px", "< 1,5 px",
         reprojection < LIMITS_BUILD["reprojection_px"]),
        ("čas výpočtu", f"{minutes:.1f} min", "≤ 30 min", minutes <= LIMITS_BUILD["minutes"]),
        ("otočenie obrazu voči kamere", f"{roll:.1f}° (mimo osi {tilt:.1f}°)", "násobok 90° ± 5°",
         near_quarter <= 5 and tilt <= 5),
    ]
    facts = [
        ("3D bodov", str(model.num_points3D())),
        ("mierka mapy voči ARCore", f"{s:.4f}"),
        ("odchýlka SfM od ARCore po nasadení", f"medián {median * 100:.1f} cm, "
         f"90. percentil {p90 * 100:.1f} cm, max {residuals.max() * 100:.1f} cm"),
        ("kamera", f"{p.width}×{p.height}, {p.info.get('device', '?')}, "
         f"{p.info.get('camera_configuration', '?')}"),
    ]
    write_report(work, f"Mapa z {p.folder.name}", checks, facts)
    draw_plan(work / "plan.png", p, {index[image.name] for image in images})
    save_map(work / "map.rrd", model, s, R, t, sfm_centers)
    return 0 if all(ok for *_, ok in checks) else 2


def write_report(folder, title, checks, facts, extra=""):
    lines = [f"# {title}", "", "| čo | hodnota | hranica | |", "|---|---|---|---|"]
    lines += [f"| {name} | {value} | {limit} | {'áno' if ok else '**nie**'} |"
              for name, value, limit, ok in checks]
    lines += ["", "| ďalej | |", "|---|---|"] + [f"| {name} | {value} |" for name, value in facts]
    text = "\n".join(lines) + "\n" + extra
    (folder / "report.md").write_text(text, encoding="utf-8")
    (folder / "report.json").write_text(json.dumps({
        "title": title,
        "checks": [{"name": n, "value": v, "limit": lim, "ok": ok} for n, v, lim, ok in checks],
        "facts": dict(facts),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(text)


def draw_plan(path, p, registered, px_per_m=100, margin_m=0.5):
    """Top view of the pass: green snapshots made it into the map, red ones did not."""
    import cv2

    xz = np.column_stack([p.centers[:, 0], p.centers[:, 2]])
    low = xz.min(0) - margin_m
    size = np.ceil((xz.max(0) + margin_m - low) * px_per_m).astype(int) + 1
    image = np.full((size[1], size[0], 3), 255, np.uint8)
    pixels = [(int((x - low[0]) * px_per_m), int(size[1] - 1 - (z - low[1]) * px_per_m)) for x, z in xz]
    cv2.polylines(image, [np.array(pixels, np.int32)], False, (200, 200, 200), 1)
    for i, pixel in enumerate(pixels):
        cv2.circle(image, pixel, 3, (60, 170, 80) if i in registered else (47, 50, 220), -1)
    cv2.imwrite(str(path), image)


def save_map(path, model, s, R, t, centers):
    """The point cloud and the cameras in Unity's axes, the same as the monitor shows."""
    import rerun as rr

    xyz = np.array([point.xyz for point in model.points3D.values()])
    colors = np.array([point.color for point in model.points3D.values()], np.uint8)
    rr.init("frilens_map")
    rr.set_sinks(rr.FileSink(str(path)))
    rr.log("world", rr.ViewCoordinates.LEFT_HAND_Y_UP, static=True)
    rr.log("world/points", rr.Points3D((s * xyz @ R.T + t) @ S, colors=colors, radii=0.01), static=True)
    rr.log("world/cameras", rr.Points3D((s * centers @ R.T + t) @ S, colors=[(255, 255, 255)], radii=0.03),
           static=True)
    rr.disconnect()
```

`S` je symetrická a sama sebe inverzná, preto `x @ S` vracia body z osí COLMAP do osí Unity.

V `main` za `--smoke` pridať podpríkazy:

```python
    sub = parser.add_subparsers(dest="command")
    make = sub.add_parser("build", help="mapa z mapovacieho prechodu")
    make.add_argument("folder", help="priečinok frilens-…-mapN stiahnutý z telefónu")
    make.add_argument("--out", help="výstup (predvolene <priečinok>-hloc vedľa neho)")
```

(pred `args = parser.parse_args(argv)`) a za `if args.smoke: return smoke()`:

```python
    if args.command == "build":
        return build(args.folder, args.out)
```

- [ ] **Step 2: Kontrola na umelom prechode**

Selftest nezahŕňa `build` (potrebuje obrázky). Overí sa skladba bez hloc:
Run: `PY tools\mapping\frilens_map.py --selftest` → `19/19`. Run:
`PY tools\mapping\frilens_map.py build --help` → nápoveda bez chyby.

- [ ] **Step 3: Commit**

```powershell
git add tools/mapping/frilens_map.py
git commit -m "feat(mapping): build: mapa, nasadenie na ARCore, správa, pôdorys a .rrd"
```

---

### Task 5: `localize`

**Files:**
- Modify: `tools/mapping/frilens_map.py`

- [ ] **Step 1: Kontrola vyhodnotenia**

Vyhodnotenie oddeliť od hloc, aby sa dalo otestovať. Pod `check_pass`:

```python
def check_evaluate(check):
    rng = np.random.default_rng(5)
    n = 20
    centers = rng.uniform(-3, 3, size=(n, 3))
    rotations = [rotation(rng) for _ in range(n)]
    offset = np.eye(3)
    # The same session: the map equals ARCore, localisation is off by 4 cm, two frames failed.
    vps = [(c + [0.04, 0, 0], r) if i >= 2 else None for i, (c, r) in enumerate(zip(centers, rotations))]
    same = evaluate(centers, rotations, offset, vps, same_session=True)
    check("vyhodnotenie: úspešnosť 18/20", same["located"] == 18)
    check("vyhodnotenie: medián chyby 4 cm", abs(same["error_m"][0] - 0.04) < 1e-9)
    # Another day: ARCore of that session is turned 30° and moved, which the fit has to undo.
    yaw = math.radians(30)
    Ry = np.array([[math.cos(yaw), 0, math.sin(yaw)], [0, 1, 0], [-math.sin(yaw), 0, math.cos(yaw)]])
    other_centers = (centers - [1, 0, 2]) @ Ry  # inverse of Ry · x + (1, 0, 2)
    other_rotations = [Ry.T @ r for r in rotations]
    other = evaluate(other_centers, other_rotations, offset, vps, same_session=False)
    check("vyhodnotenie: iný deň, zvyšok po fite 0", other["error_m"][0] < 1e-6)
    check("vyhodnotenie: iný deň, uhol po fite 0", other["error_deg"][0] < 1e-4)
```

a `SELFTESTS = (check_math, check_pass, check_evaluate)`.

- [ ] **Step 2: Spustiť, musí padnúť**

Run: `PY tools\mapping\frilens_map.py --selftest`
Expected: `CHYBA  check_evaluate spadol: NameError(...'evaluate'...)`

- [ ] **Step 3: Implementácia**

Pod `save_map`:

```python
# --- localize ----------------------------------------------------------------------

LIMITS_SAME = {"located": 0.90, "median_m": 0.10, "median_deg": 1.0, "p90_m": 0.25, "p90_deg": 3.0}
LIMITS_OTHER = {"located": 0.70, "median_m": 0.15, "median_deg": 1.5}
MIN_INLIERS = 50


def evaluate(centers, rotations, offset, vps, same_session):
    """Errors of the localised frames against ARCore of their own pass.

    centers/rotations: ARCore of the query pass (COLMAP axes). vps: per frame None, or
    (centre, world_from_camera) already in the map session's coordinates. In another session
    ARCore has its own origin and heading, so a turn about the vertical and a shift are fitted
    first (robustly) and only what is left counts."""
    found = [i for i, v in enumerate(vps) if v is not None]
    out = {"located": len(found), "total": len(vps), "error_m": (float("nan"),) * 2,
           "error_deg": (float("nan"),) * 2, "per_frame": {}}
    if not found:
        return out
    vps_c = np.array([vps[i][0] for i in found])
    ref_c = np.array([centers[i] for i in found])
    turn, shift = np.eye(3), np.zeros(3)
    if not same_session:
        if len(found) < 2:
            return out
        turn, shift, _ = ransac_yaw(ref_c, vps_c)
    errors_m = np.linalg.norm(ref_c @ turn.T + shift - vps_c, axis=1)
    errors_deg = np.array([rotation_angle(turn @ rotations[i] @ offset, vps[i][1]) for i in found])
    out["error_m"] = stats(errors_m)
    out["error_deg"] = stats(errors_deg)
    out["per_frame"] = {i: (float(m), float(d)) for i, m, d in zip(found, errors_m, errors_deg)}
    return out


def localize(map_work, folder):
    import pycolmap

    map_work = Path(map_work)
    alignment = json.loads((map_work / "alignment.json").read_text(encoding="utf-8"))
    model = pycolmap.Reconstruction(map_work / "sfm")
    q = read_pass(folder)
    out = map_work / f"localize-{q.folder.name}"
    camera = next(iter(model.cameras.values()))
    if (camera.width, camera.height) != (q.width, q.height):
        camera = pycolmap.Camera(model="PINHOLE", width=q.width, height=q.height,
                                 params=np.array(q.intrinsics))

    found = locate(model, map_work, q.folder.parent, q.names, camera, out)
    s = alignment["scale"]
    R = np.array(alignment["rotation"])
    t = np.array(alignment["translation"])
    offset = np.array(alignment["camera_offset"])
    vps, inliers = [], []
    for name in q.names:
        pose, count = found[name]
        inliers.append(count)
        if pose is None or count < MIN_INLIERS:
            vps.append(None)
            continue
        world_from_cam = pose.inverse()
        vps.append((s * R @ world_from_cam.translation + t, R @ world_from_cam.rotation.matrix()))

    same = q.session == alignment["session"]
    result = evaluate(q.centers, q.rotations, offset, vps, same_session=same)
    with open(out / "results.csv", "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["name", "time_s", "inliers", "error_m", "error_deg"])
        for i, name in enumerate(q.names):
            m, d = result["per_frame"].get(i, ("", ""))
            writer.writerow([name, f"{q.times[i]:.3f}", inliers[i], m, d])

    limits = LIMITS_SAME if same else LIMITS_OTHER
    share = result["located"] / result["total"]
    (m_med, m_p90), (d_med, d_p90) = result["error_m"], result["error_deg"]
    checks = [("lokalizovaných", f"{result['located']}/{result['total']} ({share:.0%})",
               f"≥ {limits['located']:.0%}", share >= limits["located"]),
              ("medián chyby" if same else "medián zvyšku po fite",
               f"{m_med * 100:.1f} cm, {d_med:.2f}°",
               f"≤ {limits['median_m'] * 100:.0f} cm a {limits['median_deg']}°",
               m_med <= limits["median_m"] and d_med <= limits["median_deg"])]
    if same:
        checks.append(("90. percentil chyby", f"{m_p90 * 100:.1f} cm, {d_p90:.2f}°",
                       f"≤ {limits['p90_m'] * 100:.0f} cm a {limits['p90_deg']}°",
                       m_p90 <= limits["p90_m"] and d_p90 <= limits["p90_deg"]))
    checks += covered_camera_checks(q, vps)
    facts = [("mapa", alignment["map_pass"]),
             ("referencia", "póza ARCore v tej istej relácii" if same
              else "ARCore inej relácie po fite kurzu a posunu (4 stupne voľnosti)"),
             ("inlierov (medián, 90. percentil)", "{:.0f}, {:.0f}".format(*stats(inliers)))]
    write_report(out, f"Lokalizácia {q.folder.name} v mape {alignment['map_pass']}", checks, facts)
    return 0 if all(ok for *_, ok in checks) else 2


def covered_camera_checks(q, vps):
    """After every recovered tracking loss in the pass, one of the first three snapshots
    has to be localised: the case where ARCore on its own jumped by 13 – 36 m."""
    log = q.folder.parent / f"{q.session}.csv"
    if not log.exists():
        return []
    checks = []
    for episode in loss_episodes(read_log(str(log))):
        end = episode.get("end_s")
        if end is None or end < q.times.min() or end > q.times.max():
            continue
        after = [i for i in np.argsort(q.times) if q.times[i] > end][:3]
        ok = any(vps[i] is not None for i in after)
        checks.append((f"po zakrytí kamery v {end:.0f}. s", "lokalizovaná" if ok else "nie",
                       "do 3. snímky po odkrytí", ok))
    return checks
```

a v `main` k podpríkazom:

```python
    find = sub.add_parser("localize", help="nájde snímky iného prechodu v mape")
    find.add_argument("map", help="výstup build (…-hloc)")
    find.add_argument("folder", help="priečinok frilens-…-mapN s prechodom na lokalizáciu")
```

a za vetvu `build`:

```python
    if args.command == "localize":
        return localize(args.map, args.folder)
```

- [ ] **Step 4: Spustiť, musí prejsť**

Run: `PY tools\mapping\frilens_map.py --selftest`
Expected: `23/23 kontrol prešlo`

- [ ] **Step 5: Commit**

```powershell
git add tools/mapping/frilens_map.py
git commit -m "feat(mapping): localize: úspešnosť a chyba voči ARCore, aj iný deň a po zakrytí kamery"
```

---

### Task 6: Dokumentácia a board

**Files:**
- Modify: `tools/mapping/README.md`

- [ ] **Step 1: Sekcia o výpočte mapy**

V `tools/mapping/README.md` zmeniť úvodnú vetu na „Je tu príprava notebooku, monitor a výpočet
mapy; mapovací režim je vo FriLens od 0.4.0-alpha.“ a pred `## Spojenie s telefónom` vložiť:

````markdown
## Mapa a lokalizácia

```powershell
$py = "$env:USERPROFILE\frilens-venv\Scripts\python.exe"
& $py tools\mapping\frilens_map.py --selftest      # matematika bez hloc
& $py tools\mapping\frilens_map.py --smoke         # hloc na vzorke sacre_coeur (prvýkrát sťahuje váhy)
& $py tools\mapping\frilens_map.py build <logs>\frilens-…-map1
& $py tools\mapping\frilens_map.py localize <logs>\frilens-…-map1-hloc <logs>\frilens-…-map2
```

`build` píše vedľa prechodu priečinok `…-hloc` s mapou (`sfm/`), nasadením na ARCore
(`alignment.json`), správou (`report.md`), pôdorysom (`plan.png`: zelené snímky sú v mape,
červené nie) a mračnom bodov pre Rerun (`map.rrd`). `localize` píše do `…-hloc\localize-…`
správu a `results.csv` po snímkach. Prechod z tej istej relácie (rovnaký log) sa porovnáva
s pózou ARCore priamo, prechod z iného dňa po fite kurzu a posunu. Hranice áno/nie sú zo
[specu](../../docs/2026-12-12-navrh-domaceho-testu-mapovania.md#kritériá); návratový kód 2
znamená, že niektorá neprešla.

`camera_roll_deg` v správe je otočenie obrazu voči kamere Unity. Má byť násobok 90°; inak
snímky a pózy nesedia (zlá `m_Transformation` vo FriLens alebo oneskorená póza).
````

- [ ] **Step 2: Commit a board**

```powershell
git add tools/mapping/README.md
git commit -m "docs(mapping): ako sa počíta mapa a lokalizácia"
py C:/Users/robob/.claude/plan.py edit "Výpočet mapy a lokalizácia" --stav Blokované --telo "frilens_map.py je hotový: selftest, smoke na sacre_coeur. Čaká na prvý prechod z telefónu s ARCore (domáci test)."
```

---

## Čo plán neoverí

Skutočný prechod z telefónu: či `camera_roll_deg` vyjde násobok 90°, či sedia intrinziky
z ARCore a aká je presnosť. To je domáci test.

## Výsledok a odchýlky (2026-12-12)

- `--selftest` 23/23. `--smoke` na `sacre_coeur`: 10/10 snímok, 1 kus, 1791 bodov,
  reprojekcia 0,98 px, lokalizácia 3/3, 51 s.
- **`DataLoader` bez workerov** (`single_process_loading`, volá ju `confs()`). Prvý smoke
  spadol na `WinError 1455`: párovanie v hloc spúšťa päť procesov, každý si nahrá celý torch
  s CUDA (~1,4 GB pridelenej pamäte) a vedľa otvoreného Unity (13 GB) došiel stránkovací súbor.
  Spadnutý proces navyše ostal visieť so štyrmi workermi.
- **`build` a `localize` sú rozdelené** na výpočet a `finish_build` / `finish_localize`, aby sa
  vyhodnotenie dalo overiť bez nového SfM. Overené na mape zo smoke s umelým prechodom (mierka
  0,5, kurz 30°, obraz otočený o −90°): mierka aj otočenie vyšli presne, lokalizácia v tej istej
  relácii aj „inom dni“ s chybou 0. `finish_localize` si preto sama vytvára výstupný priečinok.
- Skutočný prechod z telefónu ostáva na domáci test.

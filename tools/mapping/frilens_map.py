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


# --- hloc --------------------------------------------------------------------------


def single_process_loading():
    """Makes every torch DataLoader load in this process.

    hloc's matcher asks for 5 workers. On Windows each one is a new process that loads all of
    torch and CUDA (~1.4 GB committed apiece), and next to Unity that ran the page file out:
    WinError 1455, "The paging file is too small". Matching waits on the GPU anyway, so loading
    pairs in the main process costs next to nothing."""
    import torch.utils.data as data

    if getattr(data.DataLoader, "frilens_single_process", False):
        return

    class SingleProcess(data.DataLoader):
        frilens_single_process = True

        def __init__(self, *args, **kwargs):
            kwargs["num_workers"] = 0
            super().__init__(*args, **kwargs)

    data.DataLoader = SingleProcess


def confs():
    from hloc import extract_features, match_features

    single_process_loading()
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


SELFTESTS = (check_math, check_pass)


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
    if args.smoke:
        return smoke()
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

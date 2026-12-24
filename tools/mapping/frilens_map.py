#!/usr/bin/env python3
"""A map from a FriLens mapping pass, and localisation of another pass in it (hloc + COLMAP).

    python tools/mapping/frilens_map.py build    <logs>/frilens-20261215-183000-map1
    python tools/mapping/frilens_map.py build    <logs>/frilens-…-map1 <logs>/frilens-…-map1   (spojená mapa)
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


JUMP_M = 1.0           # a longer step at more than JUMP_MPS is ARCore relocating, not walking
JUMP_MPS = 2.0         # (the corridor passes walk at 1.4 m/s in the 99th percentile)


def arcore_segments(times, centers):
    """The number of the jump-free stretch each snapshot belongs to, from 0.

    In the faculty corridors ARCore jumped by up to 19 m and some stretches came back turned.
    Inside a stretch its positions hold together, across a jump they say nothing."""
    step = np.linalg.norm(np.diff(centers, axis=0), axis=1)
    speed = step / np.maximum(np.diff(times), 1e-3)
    return np.concatenate([[0], np.cumsum((step > JUMP_M) & (speed > JUMP_MPS))]).astype(int)


def pass_pairs(q, segments, bridge=10):
    """pairs_from_poses inside each stretch, and across every jump the snapshots next to it."""
    pairs = set()
    for number in range(segments[-1] + 1):
        rows = np.flatnonzero(segments == number)
        if len(rows) > 1:
            pairs |= pairs_from_poses([q.names[i] for i in rows], q.centers[rows], q.forwards[rows])
        if number:
            start = rows[0]
            pairs |= {tuple(sorted((a, b))) for a in q.names[max(0, start - bridge):start]
                      for b in q.names[start:start + bridge]}
    return pairs


def longest_segment(segments):
    """Mask of the stretch with the most snapshots: the one the map takes metres and axes from."""
    return segments == np.bincount(segments).argmax()


PAIR_GATE_M = 3.0      # pairs of one session farther apart than this by ARCore are not matched
PRIOR_SIGMA_M = 0.3    # how far bundle adjustment may move a snapshot from its ARCore position


def gate_pairs(pairs, centers, limit=PAIR_GATE_M):
    """Drops pairs of one session whose ARCore centers are more than limit apart.

    Retrieval pairs look-alike places: two identical frosted doors 9 m apart outside the
    faculty break room matched with 75–97 inliers and COLMAP folded the map onto itself
    (docs/findings/2026-12-22-break-room-zamena-dveri-a-priory.md). centers maps a name to
    (session, ARCore center); pairs across sessions stay, their poses share no origin."""
    def keep(a, b):
        (session_a, center_a), (session_b, center_b) = centers[a], centers[b]
        return session_a != session_b or np.linalg.norm(center_a - center_b) <= limit

    return {pair for pair in pairs if keep(*pair)}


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


def run_sfm(root, names, work, intrinsics=None, extra_pairs=(), single_camera=True,
            centers=None, priors=None):
    """Features, pairs (retrieval + extra_pairs), matching and incremental SfM.

    single_camera: one phone, one camera configuration, so COLMAP refines one set of
    intrinsics for all snapshots. centers: {name: (session, ARCore center)} for gate_pairs.
    priors: {name: ARCore center}, COLMAP position priors, so the map stays in those metres and
    axes instead of drifting where the images alone are ambiguous.
    Returns (model or None, number of pieces the map fell into)."""
    import pycolmap
    from hloc import extract_features, match_features, pairs_from_retrieval, reconstruction
    from hloc.triangulation import estimation_and_geometric_verification, import_features, import_matches

    local, global_, matcher = confs()
    work.mkdir(parents=True, exist_ok=True)
    features = extract_features.main(local, root, image_list=names, feature_path=work / "features.h5")
    descriptors = extract_features.main(global_, root, image_list=names, feature_path=work / "global.h5")
    pairs_from_retrieval.main(descriptors, work / "pairs-retrieval.txt",
                              num_matched=min(10, len(names) - 1))
    pairs = read_pairs(work / "pairs-retrieval.txt") | set(extra_pairs)
    if centers:
        before = len(pairs)
        pairs = gate_pairs(pairs, centers)
        print(f"párov {before}, po vyradení vzdialených nad {PAIR_GATE_M:g} m {len(pairs)}", flush=True)
    (work / "pairs.txt").write_text("".join(f"{a} {b}\n" for a, b in sorted(pairs)), encoding="utf-8")
    matches = match_features.main(matcher, work / "pairs.txt", features=features,
                                  matches=work / "matches.h5")

    options = {}
    if intrinsics and intrinsics[0] > 0:
        fx, fy, cx, cy = intrinsics
        options = {"camera_model": "OPENCV", "camera_params": f"{fx},{fy},{cx},{cy},0,0,0,0"}
    # hloc's reconstruction.main step by step, to write the priors between import and mapping.
    sfm = work / "sfm"
    sfm.mkdir(parents=True, exist_ok=True)
    database = sfm / "database.db"
    pycolmap.logging.set_log_destination(pycolmap.logging.INFO, sfm / "colmap.LOG.")
    reconstruction.create_empty_db(database)
    reconstruction.import_images(root, database, pycolmap.CameraMode.SINGLE if single_camera
                                 else pycolmap.CameraMode.AUTO, names, options)
    image_ids = reconstruction.get_image_ids(database)
    with pycolmap.Database.open(database) as db:
        import_features(image_ids, db, features)
        import_matches(image_ids, db, work / "pairs.txt", matches, None, False)
        for image in db.read_all_images() if priors else ():
            if image.name in priors:
                db.write_pose_prior(pycolmap.PosePrior(
                    corr_data_id=image.data_id, position=priors[image.name],
                    position_covariance=np.eye(3) * PRIOR_SIGMA_M ** 2,
                    coordinate_system=pycolmap.PosePriorCoordinateSystem.CARTESIAN))
    estimation_and_geometric_verification(database, work / "pairs.txt", False)
    mapper = {"use_prior_position": True, "use_robust_loss_on_prior_position": False} if priors else None
    model = reconstruction.run_reconstruction(sfm, database, root, False, mapper)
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


# --- build -------------------------------------------------------------------------

LIMITS_BUILD = {"registered": 0.90, "pieces": 1, "reprojection_px": 1.5, "minutes": 30.0}


def map_name(passes):
    """<first pass>+<time-mapN of the others>, e.g. frilens-20261221-123845-map1+124634-map1."""
    return "+".join([passes[0].folder.name] + [p.folder.name.split("-", 2)[-1] for p in passes[1:]])


def check_passes(passes):
    """None, or why these passes cannot make one map."""
    if len({p.folder.parent.resolve() for p in passes}) > 1:
        return "prechody musia byť v jednom priečinku logov"
    if len({(p.width, p.height) for p in passes}) > 1:
        return "prechody majú iné rozlíšenie snímok, teda inú kameru (telefón a GoPro sa nemiešajú)"
    if len({p.folder.name for p in passes}) < len(passes):
        return "ten istý prechod je zadaný dvakrát"
    return None


def build(folders, out=None):
    """A map from one pass, or from several stitched together by the images alone.

    Each pass keeps its own ARCore only for pairs inside it: other sessions have another origin
    and heading, so poses say nothing about pairs across passes; retrieval finds those. The map
    takes metres and axes from the first pass: its ARCore positions are the priors in bundle
    adjustment, the other passes join by the images. Where ARCore jumped, the stretches between
    jumps count as separate sessions and only the longest one of the first pass gives priors."""
    started = time.time()
    passes = [read_pass(folder) for folder in folders]
    problem = check_passes(passes)
    if problem:
        print(f"CHYBA  {problem}")
        return 1
    p = passes[0]
    work = Path(out) if out else p.folder.parent / f"{map_name(passes)}-hloc"
    names = [name for q in passes for name in q.names]
    segments = [arcore_segments(q.times, q.centers) for q in passes]
    pairs = set().union(*(pass_pairs(q, seg) for q, seg in zip(passes, segments)))
    print(f"{len(names)} snímok z {', '.join(q.folder.name for q in passes)}, výstup {work}", flush=True)

    centers = {name: ((q.folder.name, int(number)) if seg[-1] else q.session, c)
               for q, seg in zip(passes, segments)
               for name, c, number in zip(q.names, q.centers, seg)}
    main_part = longest_segment(segments[0])
    if segments[0][-1]:
        print(f"skokov ARCore {segments[0][-1]}, priors z najdlhšieho úseku: "
              f"{main_part.sum()} z {len(p.names)} snímok", flush=True)
    model, pieces = run_sfm(p.folder.parent, names, work, p.intrinsics, pairs,
                            centers=centers, priors={name: c for name, c, use in
                                                    zip(p.names, p.centers, main_part) if use})
    if model is None or model.num_reg_images() < 3:
        print("CHYBA  nevznikla mapa (menej než 3 zaradené snímky)")
        return 1
    return finish_build(passes, work, model, pieces, started)


def finish_build(passes, work, model, pieces, started):
    """Everything after SfM: alignment to ARCore of the first pass, camera roll, report, plan, .rrd."""
    p = passes[0]
    index = {name: i for i, name in enumerate(p.names)}
    images = [model.images[i] for i in model.reg_image_ids()]
    total = sum(len(q.names) for q in passes)
    segments = arcore_segments(p.times, p.centers)
    main_part = longest_segment(segments)
    mine = [image for image in images if image.name in index and main_part[index[image.name]]]
    if len(mine) < 3:
        print(f"CHYBA  z prvého prechodu sú v mape len {len(mine)} snímky, mapa sa nedá nasadiť na ARCore")
        return 1
    rows = [index[image.name] for image in mine]
    sfm_centers = np.array([image.projection_center() for image in images])
    mine_centers = np.array([image.projection_center() for image in mine])
    s, R, t, residuals = align(mine_centers, p.centers[rows])
    image_rotations = [R @ image.cam_from_world().rotation.matrix().T for image in mine]
    offset = camera_offset([p.rotations[i] for i in rows], image_rotations)
    roll = roll_degrees(offset)
    tilt = rotation_angle(offset, np.array([[math.cos(math.radians(roll)), -math.sin(math.radians(roll)), 0],
                                            [math.sin(math.radians(roll)), math.cos(math.radians(roll)), 0],
                                            [0, 0, 1]]))
    alignment = {
        "map_pass": p.folder.name, "session": p.session, "images_root": str(p.folder.parent),
        "passes": [q.folder.name for q in passes],
        "scale": s, "rotation": R.tolist(), "translation": t.tolist(),
        "camera_offset": offset.tolist(), "camera_roll_deg": roll, "camera_tilt_deg": tilt,
    }
    (work / "alignment.json").write_text(json.dumps(alignment, indent=2), encoding="utf-8")

    registered = len(images) / total
    reprojection = model.compute_mean_reprojection_error()
    minutes = (time.time() - started) / 60
    limit_min = LIMITS_BUILD["minutes"] * len(passes)
    median, p90 = stats(residuals)
    near_quarter = abs(roll / 90 - round(roll / 90)) * 90
    checks = [
        ("snímok v mape", f"{len(images)}/{total} ({registered:.0%})", "≥ 90 %",
         registered >= LIMITS_BUILD["registered"]),
        ("kusov mapy", str(pieces), "1", pieces == LIMITS_BUILD["pieces"]),
        ("reprojekčná chyba", f"{reprojection:.2f} px", "< 1,5 px",
         reprojection < LIMITS_BUILD["reprojection_px"]),
        ("čas výpočtu", f"{minutes:.1f} min", f"≤ {limit_min:.0f} min", minutes <= limit_min),
        ("otočenie obrazu voči kamere", f"{roll:.1f}° (mimo osi {tilt:.1f}°)", "násobok 90° ± 5°",
         near_quarter <= 5 and tilt <= 5),
    ]
    facts = [
        ("3D bodov", str(model.num_points3D())),
        ("mierka mapy voči ARCore", f"{s:.4f}" + (f" (z {p.folder.name})" if len(passes) > 1 else "")),
        ("odchýlka SfM od ARCore po nasadení", f"medián {median * 100:.1f} cm, "
         f"90. percentil {p90 * 100:.1f} cm, max {residuals.max() * 100:.1f} cm"),
        ("kamera", f"{p.width}×{p.height}, {p.info.get('device', '?')}, "
         f"{p.info.get('camera_configuration', '?')}"),
    ]
    if segments[-1]:
        facts.append(("skoky ARCore v prvom prechode", f"{segments[-1]}, mierka, odchýlka a otočenie "
                      f"sú z najdlhšieho úseku ({main_part.sum()} z {len(p.names)} snímok)"))
    # The other passes: how many of their snapshots joined, and whether their own ARCore agrees
    # with the map once its origin and heading are fitted. Low agreement there is ARCore's
    # doing (jumps) or a wrong join; the plan of the first pass cannot show either.
    for q in passes[1:]:
        at = {name: i for i, name in enumerate(q.names)}
        theirs = [image for image in images if image.name in at]
        line = f"{len(theirs)}/{len(q.names)} snímok v mape"
        if len(theirs) >= 3:
            placed = s * np.array([image.projection_center() for image in theirs]) @ R.T + t
            _, _, close = ransac_yaw(q.centers[[at[image.name] for image in theirs]], placed)
            line += f", ARCore po fite kurzu a posunu do 25 cm pri {close.mean():.0%} snímok"
        facts.append((f"prechod {q.folder.name}", line))
    title = " + ".join(q.folder.name for q in passes)
    write_report(work, f"Mapa z {title}", checks, facts)
    draw_plan(work / "plan.png", p, {index[image.name] for image in images if image.name in index})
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


def pose_lag(times, centers, rotations, offset, vps, same_session, steps_ms=range(-200, 201, 10)):
    """How far in time the logged ARCore pose sits from its image: (best dt in ms, median angle
    error at it, at 0). ARCore rotations are slerped between snapshots and shifted by dt.

    The first home pass came out at +40 ms (the pose one ARCore frame older than the image),
    which cost 0.6° of the 2.5° median; 0 ms means the pose and the image match."""
    from scipy.spatial.transform import Rotation, Slerp

    found = [i for i, v in enumerate(vps) if v is not None]
    if len(found) < 10 or len(times) < 3:
        return None
    vps_c = np.array([vps[i][0] for i in found])
    turn, shift = np.eye(3), np.zeros(3)
    if not same_session:
        turn, shift, _ = ransac_yaw(np.asarray(centers)[found], vps_c)
    order = np.argsort(times)
    slerp = Slerp(np.asarray(times)[order], Rotation.from_matrix(np.array(rotations)[order]))
    errors = {}
    for dt in steps_ms:
        shifted = slerp(np.clip(np.asarray(times)[found] + dt / 1000, times.min(), times.max())).as_matrix()
        errors[dt] = float(np.median([rotation_angle(turn @ R @ offset, vps[i][1])
                                      for R, i in zip(shifted, found)]))
    best = min(errors, key=errors.get)
    return best, errors[best], errors.get(0, float("nan"))


def camera_key(info):
    """What fixes the turn of the saved image against the Unity camera: the phone and how the
    image was oriented. capture.json of a pass has all three."""
    return (info.get("device"), info.get("screen_orientation"), info.get("transformation"))


def camera_offset_for(logs, key):
    """(offset, map name, tilt) from the map of this phone whose image turn sat closest to a
    quarter turn, or None. The offset belongs to the phone, not to a map: a map built with
    poses one frame late (0.4.0) carried a skewed one, 1.77° instead of 0.93° (2026-12-13)."""
    best = None
    for path in Path(logs).glob("*-hloc/alignment.json"):
        alignment = json.loads(path.read_text(encoding="utf-8"))
        info_path = Path(alignment.get("images_root", logs)) / alignment.get("map_pass", "") / "capture.json"
        if "camera_tilt_deg" not in alignment or not info_path.is_file():
            continue
        if camera_key(json.loads(info_path.read_text(encoding="utf-8"))) != key:
            continue
        if best is None or alignment["camera_tilt_deg"] < best[2]:
            best = (np.array(alignment["camera_offset"]), alignment["map_pass"], alignment["camera_tilt_deg"])
    return best


def localize(map_work, folder, offset_from=None):
    import pycolmap

    map_work = Path(map_work)
    alignment = json.loads((map_work / "alignment.json").read_text(encoding="utf-8"))
    q = read_pass(folder)
    if offset_from:
        other = json.loads((Path(offset_from) / "alignment.json").read_text(encoding="utf-8"))
        alignment["camera_offset"] = other["camera_offset"]
        alignment["_offset_source"] = f"{other['map_pass']} (zadané)"
    else:
        best = camera_offset_for(q.folder.parent, camera_key(q.info)) if q.info else None
        if best is not None:
            alignment["camera_offset"] = best[0].tolist()
            alignment["_offset_source"] = f"{best[1]}, mimo osi {best[2]:.1f}° (najlepšia mapa telefónu)"
    model = pycolmap.Reconstruction(map_work / "sfm")
    out = map_work / f"localize-{q.folder.name}"
    camera = next(iter(model.cameras.values()))
    if (camera.width, camera.height) != (q.width, q.height):
        camera = pycolmap.Camera(model="PINHOLE", width=q.width, height=q.height,
                                 params=np.array(q.intrinsics))

    found = locate(model, map_work, q.folder.parent, q.names, camera, out)
    return finish_localize(q, alignment, out, found)


def finish_localize(q, alignment, out, found):
    """Everything after PnP: errors against ARCore, results.csv and the report."""
    out.mkdir(parents=True, exist_ok=True)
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
        # The localised pose too (map session, COLMAP axes, world_from_camera row-major), so the
        # errors can be taken apart afterwards without running hloc again.
        writer.writerow(["name", "time_s", "inliers", "error_m", "error_deg", "cx", "cy", "cz"]
                        + [f"r{a}{b}" for a in range(3) for b in range(3)])
        for i, name in enumerate(q.names):
            m, d = result["per_frame"].get(i, ("", ""))
            pose = [f"{v:.6f}" for v in (*vps[i][0], *vps[i][1].ravel())] if vps[i] is not None else [""] * 12
            writer.writerow([name, f"{q.times[i]:.3f}", inliers[i], m, d] + pose)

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
    if same and result["located"] >= 2:
        # Same log, but ARCore may still have reset its origin between the passes (a camera
        # restart, a relocalisation). Then the raw comparison measures the reset, not the map.
        fitted = evaluate(q.centers, q.rotations, offset, vps, same_session=False)
        frame_ok = not (m_med > max(3 * fitted["error_m"][0], 0.15))
        checks.append(("súradnice ARCore oboch prechodov", "rovnaké" if frame_ok
                       else f"posunuté: po fite {fitted['error_m'][0] * 100:.1f} cm, {fitted['error_deg'][0]:.2f}°",
                       "bez resetu medzi prechodmi", frame_ok))
    checks += covered_camera_checks(q, vps)
    facts = [("mapa", alignment["map_pass"]),
             ("referencia", "póza ARCore v tej istej relácii" if same
              else "ARCore inej relácie po fite kurzu a posunu (4 stupne voľnosti)"),
             ("inlierov (medián, 90. percentil)", "{:.0f}, {:.0f}".format(*stats(inliers))),
             ("otočenie obrazu voči kamere", alignment.get("_offset_source", f"{alignment['map_pass']} (z tejto mapy)"))]
    lag = pose_lag(q.times, q.centers, q.rotations, offset, vps, same)
    if lag:
        facts.append(("časový posun pózy voči obrazu (odhad)",
                      f"{lag[0]:+d} ms: uhol {lag[1]:.2f}° namiesto {lag[2]:.2f}°"))
    write_report(out, f"Lokalizácia {q.folder.name} v mape {alignment['map_pass']}", checks, facts)
    return 0 if all(ok for *_, ok in checks) else 2


def covered_camera_checks(q, vps):
    """After every recovered tracking loss in the pass, one of the first three snapshots
    has to be localised: the case where ARCore on its own jumped by 13 – 36 m."""
    log = q.folder.parent / f"{q.session}.csv"
    if not log.exists():
        return []
    run = read_log(str(log))
    # map-start changes the camera resolution and ARCore drops tracking for ~1.5 s; that is not a
    # covered camera (the second home pass reported it as one).
    starts = [t for _, t, label in run.events() if label.startswith("map-start") and t is not None]
    checks = []
    for episode in loss_episodes(run):
        end = episode.get("end_s")
        if end is None or end < q.times.min() or end > q.times.max():
            continue
        if any(0 <= episode["start_s"] - s <= 3.0 for s in starts):
            continue
        after = [i for i in np.argsort(q.times) if q.times[i] > end][:3]
        ok = any(vps[i] is not None for i in after)
        checks.append((f"po zakrytí kamery v {end:.0f}. s", "lokalizovaná" if ok else "nie",
                       "do 3. snímky po odkrytí", ok))
    return checks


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

    # A second pass in another session, at the very same coordinates: its ARCore origin means
    # nothing to the first pass, so no pose pair may cross between them.
    other = root / "frilens-20990101-001500-map1"
    write_pass(other, [((0.3 * i, 1.4, 0.0), 0.0) for i in range(6)])
    q = read_pass(other)
    both = [p, q]
    pairs = set().union(*(pairs_from_poses(x.names, x.centers, x.forwards, k=2) for x in both))
    check("spojenie: páry z póz len vnútri prechodu", all(a.split("/")[0] == b.split("/")[0] for a, b in pairs))
    check("spojenie: meno mapy", map_name(both) == "frilens-20990101-000000-map1+001500-map1")
    check("spojenie: prechody sa dajú spojiť", check_passes(both) is None)
    check("spojenie: ten istý prechod dvakrát nie", check_passes([p, p]) is not None)
    gopro = root / "frilens-20990101-000000-map1-gopro"
    write_pass(gopro, [((0.0, 1.4, 0.0), 0.0)])
    (gopro / "frames.csv").write_text((gopro / "frames.csv").read_text(encoding="utf-8")
                                      .replace("1920,1080", "2028,2704"), encoding="utf-8")
    check("spojenie: telefón a GoPro nie", check_passes([p, read_pass(gopro)]) is not None)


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

    # A camera panning at 45°/s whose logged pose is 40 ms behind its image.
    times = np.arange(0.0, 10.0, 0.2)
    pan = lambda t: quat_to_matrix([0, math.sin(math.radians(45 * t) / 2), 0, math.cos(math.radians(45 * t) / 2)])
    lagged = [(c, pan(t + 0.04)) for c, t in zip(centers[:1].repeat(len(times), 0), times)]
    lag = pose_lag(times, centers[:1].repeat(len(times), 0), [pan(t) for t in times], offset, lagged, True)
    check("posun pózy: nájde +40 ms", lag is not None and lag[0] == 40 and lag[1] < 0.05)

    # Tracking drops at map-start (camera restart) and again later (a hand over the lens): only
    # the second is a covered-camera test.
    root = Path(tempfile.mkdtemp(prefix="frilens-map-"))
    folder = root / "frilens-20990101-000000-map1"
    write_pass(folder, [((0.1 * i, 1.4, 0.0), 0.0) for i in range(120)])
    (root / "frilens-20990101-000000.csv").write_text("\n".join([
        "time_s,event", "10.000,map-start 1; frilens-20990101-000000-map1; camera 1920x1080",
        "10.300,tracking-lost None", "12.000,tracking-regained after 1.7 s; was None",
        "30.000,tracking-lost InsufficientFeatures",
        "45.000,tracking-regained after 15.0 s; was InsufficientFeatures"]) + "\n", encoding="utf-8")
    covered = covered_camera_checks(read_pass(folder), [(np.zeros(3), np.eye(3))] * 120)
    check("zakrytie: prerušenie pri map-start sa nepočíta", [c[0] for c in covered] == ["po zakrytí kamery v 45. s"])

    # The same log, but ARCore reset in between: raw errors are the reset, fitted ones are ~0.
    reset = evaluate(other_centers, other_rotations, offset, vps, same_session=True)
    fitted = evaluate(other_centers, other_rotations, offset, vps, same_session=False)
    check("reset ARCore medzi prechodmi sa dá rozoznať",
          reset["error_m"][0] > max(3 * fitted["error_m"][0], 0.15))


def check_camera_offset(check):
    logs = Path(tempfile.mkdtemp(prefix="frilens-offset-"))

    def fake_map(name, device, tilt, value):
        (logs / name).mkdir()
        (logs / name / "capture.json").write_text(json.dumps(
            {"device": device, "screen_orientation": "Portrait", "transformation": "MirrorX"}), encoding="utf-8")
        (logs / f"{name}-hloc").mkdir()
        (logs / f"{name}-hloc" / "alignment.json").write_text(json.dumps(
            {"map_pass": name, "images_root": str(logs), "camera_tilt_deg": tilt,
             "camera_offset": (np.eye(3) * value).tolist()}), encoding="utf-8")

    fake_map("noc-map1", "Phone A", 1.7, 1.0)
    fake_map("rano-map1", "Phone A", 0.7, 2.0)
    fake_map("iny-map1", "Phone B", 0.1, 3.0)
    key = ("Phone A", "Portrait", "MirrorX")
    best = camera_offset_for(logs, key)
    check("offset: z mapy toho istého telefónu s najmenšou odchýlkou mimo osi",
          best is not None and best[1] == "rano-map1" and best[0][0, 0] == 2.0)
    check("offset: neznámy telefón nič", camera_offset_for(logs, ("Phone C", "Portrait", "MirrorX")) is None)


def check_gate(check):
    centers = {"a": ("s1", np.zeros(3)), "b": ("s1", np.array([5.0, 0, 0])),
               "c": ("s1", np.array([2.0, 0, 0])), "d": ("s2", np.array([9.0, 0, 0]))}
    kept = gate_pairs({("a", "b"), ("a", "c"), ("a", "d")}, centers)
    check("páry: v jednej relácii nad 3 m preč, do 3 m a naprieč reláciami ostávajú",
          kept == {("a", "c"), ("a", "d")})


def check_segments(check):
    times = np.arange(8) * 0.5
    walk = np.array([[0.5 * i, 0, 0] for i in range(8)])
    check("skoky: chôdza je jeden úsek", not arcore_segments(times, walk).any())
    jumped = walk + np.array([[0, 0, 19.0 if i >= 5 else 0] for i in range(8)])
    segments = arcore_segments(times, jumped)
    check("skoky: skok o 19 m delí prechod", segments.tolist() == [0, 0, 0, 0, 0, 1, 1, 1])
    check("skoky: priors z najdlhšieho úseku", longest_segment(segments).tolist() == [True] * 5 + [False] * 3)
    slow = times.copy()
    slow[5:] += 60
    check("skoky: dlhá pauza bez rýchleho posunu nie je skok", not arcore_segments(slow, walk).any())
    q = Pass(Path("s-map1"), [f"s-map1/{i}.jpg" for i in range(8)], times, jumped, [np.eye(3)] * 8,
             np.tile([0.0, 0, 1], (8, 1)), (1, 1, 1, 1), 1, 1, {})
    pairs = pass_pairs(q, segments, bridge=1)
    check("skoky: cez skok ide len most susedných snímok",
          {(a, b) for a, b in pairs if (int(a[7]) < 5) != (int(b[7]) < 5)} == {("s-map1/4.jpg", "s-map1/5.jpg")})


SELFTESTS = (check_math, check_pass, check_evaluate, check_camera_offset, check_gate, check_segments)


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
    sub = parser.add_subparsers(dest="command")
    make = sub.add_parser("build", help="mapa z mapovacieho prechodu alebo z viacerých spolu")
    make.add_argument("folder", nargs="+", help="priečinky frilens-…-mapN; pri viacerých dá mapa metre a osi prvého")
    make.add_argument("--out", help="výstup (predvolene <prvý>+<ďalšie>-hloc vedľa nich)")
    find = sub.add_parser("localize", help="nájde snímky iného prechodu v mape")
    find.add_argument("map", help="výstup build (…-hloc)")
    find.add_argument("folder", help="priečinok frilens-…-mapN s prechodom na lokalizáciu")
    find.add_argument("--offset-from", help="vziať otočenie obrazu z tejto mapy (…-hloc); inak z najlepšej mapy telefónu")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.smoke:
        return smoke()
    if args.command == "build":
        return build(args.folder, args.out)
    if args.command == "localize":
        return localize(args.map, args.folder, args.offset_from)
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

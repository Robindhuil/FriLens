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

#!/usr/bin/env python3
"""Live position from images: the phone asks with a snapshot, the notebook answers where the map lies.

    python tools/mapping/frilens_monitor.py live --locate <logs>/frilens-…-map1-hloc
    python tools/mapping/frilens_live.py check <logs>/frilens-…-map1-hloc <logs>/frilens-…-map1
    python tools/mapping/frilens_live.py check <mapa> <prechod> --port 47800 --seconds 60
    python tools/mapping/frilens_live.py --selftest

The monitor runs Live and hands it every `ask` (protocol.py). check replays a recorded pass
without a phone and compares it with what `frilens_map.py localize` found: directly, or with
--port as if it were the phone, in real time against a running monitor.

The answer is not where the phone is but where the map lies in ARCore's coordinates. That stays
true while the notebook computes and the phone walks on, so the delay does not move the overlay.
Axes as in frilens_map.py; what leaves in `cloud` and `place` is Unity's.
Design: docs/2026-12-24-navrh-ziveho-testu.md.
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import json
import math
import queue
import socket
import sys
import threading
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np

from frilens_map import (MIN_INLIERS, S, camera_key, camera_offset_for, confs, evaluate, ransac_yaw,
                         read_pass, unity_to_colmap)
from protocol import PORT, Reader, encode

CANDIDATES = 10     # 5 would save 0.4 s of 0.9 and lose a tenth of the snapshots
KEEP = 3            # answers the placement is the median of
CLOUD_POINTS = 4000
CLOUD_STEP_M = 0.05


def turn(degrees):
    """Rotation about the vertical. The same matrix in Unity's axes and in COLMAP's."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def heading(R):
    """Degrees of the turn about the vertical closest to R."""
    return math.degrees(math.atan2(R[0, 2] - R[2, 0], R[0, 0] + R[2, 2]))


class Placer:
    """Where the map lies in ARCore's coordinates, as the median of the last few answers.

    One answer is good to about 10 cm, but one in a hundred is off by more than half a metre."""

    def __init__(self):
        self.origin = None
        self.recent = deque(maxlen=KEEP)

    def add(self, origin, centre, rotation, map_centre, map_rotation):
        """centre, rotation: the image camera by ARCore; map_*: the same camera in the map.
        origin changes when ARCore's coordinates do, older answers are then worthless.
        Returns (degrees, shift): arcore = turn(degrees) · map + shift."""
        if origin != self.origin:
            self.origin = origin
            self.recent.clear()
        self.recent.append((heading(rotation @ map_rotation.T), centre, map_centre))
        last = self.recent[-1][0]
        degrees = last + float(np.median([(h - last + 180) % 360 - 180 for h, *_ in self.recent]))
        return degrees, np.median([c - turn(degrees) @ m for _, c, m in self.recent], axis=0)


def thin_cloud(xyz, seen, limit=CLOUD_POINTS, step=CLOUD_STEP_M):
    """The points most snapshots saw, one per cube of `step`, at most `limit`."""
    order = np.argsort(-np.asarray(seen), kind="stable")
    _, first = np.unique(np.floor(np.asarray(xyz)[order] / step).astype(np.int64), axis=0, return_index=True)
    return np.asarray(xyz)[order[np.sort(first)[:limit]]]


class Locator:
    """The networks and one map kept in memory. Does what frilens_map.locate does for one JPEG."""

    def __init__(self, work):
        import h5py
        import pycolmap
        import torch
        from hloc import extractors, matchers
        from hloc.utils.base_model import dynamic_load

        work = Path(work)
        self.alignment = json.loads((work / "alignment.json").read_text(encoding="utf-8"))
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        local, global_, matcher = confs()
        self.superpoint, self.netvlad, self.lightglue = (
            dynamic_load(package, conf["model"]["name"])(dict(conf["model"])).eval().to(self.device)
            for package, conf in ((extractors, local), (extractors, global_), (matchers, matcher)))
        self.sizes = [conf["preprocessing"]["resize_max"] for conf in (local, global_)]

        self.pieces = []       # (model, scale, rotation, translation, {name: 3D point of each keypoint, or -1})
        for a in (self.alignment, *self.alignment.get("pieces", [])):
            model = pycolmap.Reconstruction(work / a.get("model", "sfm"))
            points = {image.name: np.array([p.point3D_id if p.has_point3D() else -1 for p in image.points2D],
                                           dtype=np.int64)
                      for image in model.images.values() if image.has_pose}
            self.pieces.append((model, a["scale"], np.array(a["rotation"]), np.array(a["translation"]), points))
        self.camera = next(iter(self.pieces[0][0].cameras.values()))

        self.names = sorted(set().union(*(points for *_, points in self.pieces)))
        with h5py.File(work / "global.h5", "r") as file:
            self.descriptors = torch.from_numpy(np.stack(
                [file[name]["global_descriptor"][()] for name in self.names])).float().to(self.device)
        with h5py.File(work / "features.h5", "r") as file:
            self.features = {name: {key: file[name][key][()] for key in
                                    ("keypoints", "descriptors", "scores", "image_size")} for name in self.names}

    def cloud(self):
        """The points of the map in Unity's axes, metres of the map, (n, 3) float32."""
        xyz, seen = [], []
        for model, scale, R, t, _ in self.pieces:
            points = list(model.points3D.values())
            xyz.append(scale * np.array([p.xyz for p in points]) @ R.T + t)
            seen += [p.track.length() for p in points]
        return (thin_cloud(np.concatenate(xyz), seen) @ S).astype("<f4")

    def _side(self, number, features):
        """One image of a pair the way hloc reads it from its files."""
        w, h = (int(v) for v in features["image_size"])
        side = {key: self.torch.as_tensor(value).float()[None].to(self.device) for key, value in features.items()}
        return {key + number: value for key, value in side.items()} | {
            "image" + number: self.torch.empty((1, 1, h, w))}

    def find(self, jpeg, intrinsics):
        """(camera centre, world_from_camera) in the map, in metres, or None; and the inliers."""
        with self.torch.inference_mode():
            return self._find(jpeg, intrinsics)

    def _find(self, jpeg, intrinsics):
        import pycolmap

        data = np.frombuffer(jpeg, np.uint8)
        gray = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE | cv2.IMREAD_IGNORE_ORIENTATION)
        color = cv2.imdecode(data, cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        if gray is None or color is None:
            raise ValueError("snímka sa nedá prečítať ako JPEG")
        h, w = gray.shape

        def shrink(image, largest):
            scale = min(1.0, largest / max(w, h))
            size = (int(round(w * scale)), int(round(h * scale)))
            image = cv2.resize(image.astype(np.float32), size, interpolation=cv2.INTER_AREA)
            return self.torch.from_numpy(np.atleast_3d(image).transpose(2, 0, 1)[None] / 255).to(self.device)

        small = shrink(gray, self.sizes[0])
        found = {key: value[0] for key, value in self.superpoint({"image": small}).items()}
        ratio = self.torch.tensor([w / small.shape[-1], h / small.shape[-2]], device=self.device)
        found["keypoints"] = (found["keypoints"] + 0.5) * ratio - 0.5
        found["image_size"] = np.array([w, h])
        query = self._side("0", found)

        descriptor = self.netvlad({"image": shrink(color[:, :, ::-1], self.sizes[1])})["global_descriptor"][0]
        near = self.torch.topk(self.descriptors @ descriptor, min(CANDIDATES, len(self.names))).indices.tolist()
        pairs = [[] for _ in self.pieces]     # per piece (keypoint, 3D point)
        for name in (self.names[i] for i in near):
            match = self.lightglue(query | self._side("1", self.features[name]))["matches0"][0].cpu().numpy()
            mine = np.flatnonzero(match >= 0)
            for (*_, points), collected in zip(self.pieces, pairs):
                if name in points:
                    ids = points[name][match[mine]]
                    collected.append(np.stack([mine[ids >= 0], ids[ids >= 0]], axis=1))

        camera = self.camera
        if (camera.width, camera.height) != (w, h):
            camera = pycolmap.Camera(model="PINHOLE", width=w, height=h, params=np.array(intrinsics, float))
        keypoints = found["keypoints"].cpu().numpy().astype(float) + 0.5     # COLMAP's pixel centres
        best, pose = 0, None
        for (model, scale, R, t, _), collected in zip(self.pieces, pairs):
            unique = np.unique(np.concatenate(collected), axis=0) if collected else np.zeros((0, 2), np.int64)
            if len(unique) < 4:
                continue
            result = pycolmap.estimate_and_refine_absolute_pose(
                keypoints[unique[:, 0]], np.array([model.points3D[i].xyz for i in unique[:, 1]]), camera,
                {"ransac": {"max_error": 12}})
            if result and int(result["num_inliers"]) > best:
                best = int(result["num_inliers"])
                camera_in_map = result["cam_from_world"].inverse()
                pose = (scale * R @ camera_in_map.translation + t, R @ camera_in_map.rotation.matrix())
        return (pose if best >= MIN_INLIERS else None), best


class Live:
    """Answers the phone's questions on its own thread, so the monitor keeps drawing."""

    def __init__(self, work, locator=None):
        self.locator = locator or Locator(work)
        self.logs = Path(self.locator.alignment.get("images_root", Path(work).parent))
        self.cloud = self.locator.cloud()
        self.placer = Placer()
        self.offsets = {}
        self.connection = None
        self.link = 0
        self.jobs = queue.Queue()
        self.done = queue.Queue()
        self.last = None
        self.missed = 0
        threading.Thread(target=self._run, daemon=True, name="FriLens live").start()

    # --- the monitor's thread

    def connected(self, connection):
        """A phone came: it gets the map's points, which also switches its live mode on."""
        self.connection = connection
        self.link += 1     # maybe another app run, whose jump count starts from 0 again
        with contextlib.suppress(OSError):
            connection.sendall(encode({"t": "cloud"}, self.cloud.tobytes()))

    def ask(self, header, jpeg):
        with contextlib.suppress(queue.Empty):
            self.jobs.get_nowait()     # nobody waits for the older question any more
        self.jobs.put((self.connection, self.link, header, jpeg, time.monotonic()))

    def drain(self):
        """What was answered since the last call: [(question, answer, pose in the map or None, error)]."""
        out = []
        with contextlib.suppress(queue.Empty):
            while True:
                out.append(self.done.get_nowait())
        for _, answer, _, _ in out:
            self.last, self.missed = answer, 0 if answer["ok"] else self.missed + 1
        return out

    def line(self):
        if self.last is None:
            return "čaká na prvú snímku"
        if self.missed:
            return f"nenájdená {self.missed}×"
        return f"{self.last['inl']} bodov, {self.last['ms'] / 1000:.1f} s"

    # --- the worker

    def offset(self, key):
        """The fixed turn of this phone's image against its Unity camera, from its best map."""
        if key not in self.offsets:
            best = camera_offset_for(self.logs, key)
            if best is None:
                raise ValueError(f"žiadna mapa v {self.logs} nie je z telefónu {key}, otočenie obrazu nepoznám")
            self.offsets[key] = best[0]
        return self.offsets[key]

    def answer(self, link, header, jpeg):
        """(answer without the time, pose in the map or None)"""
        answer = {"t": "place", "id": header["id"], "gen": header["gen"], "time": header["time"], "ok": False}
        offset = self.offset(camera_key(header["cam"]))
        pose, answer["inl"] = self.locator.find(jpeg, header["k"])
        if pose is not None:
            centre, rotation = unity_to_colmap(header["p"], header["q"])
            degrees, shift = self.placer.add((link, header["gen"]), centre, rotation @ offset, *pose)
            half = math.radians(degrees) / 2
            answer |= {"ok": True, "p": [round(float(v), 4) for v in S @ shift],
                       "q": [0.0, round(math.sin(half), 6), 0.0, round(math.cos(half), 6)]}
        return answer, pose

    def _run(self):
        while True:
            connection, link, header, jpeg, since = self.jobs.get()
            pose, error = None, None
            try:
                answer, pose = self.answer(link, header, jpeg)
            except Exception as problem:  # one bad question must not end the answering
                answer = {"t": "place", "id": header.get("id"), "gen": header.get("gen"),
                          "time": header.get("time"), "ok": False, "inl": 0}
                error = f"živá poloha: {problem!r}"
            answer["ms"] = round((time.monotonic() - since) * 1000)
            with contextlib.suppress(OSError):  # the cable went; the next connection asks again
                connection.sendall(encode(answer))
            self.done.put((header, answer, pose, error))


# --- check -------------------------------------------------------------------------


def questions(q, seconds=None):
    """What the phone would send for every snapshot of a recorded pass: (index, header, jpeg)."""
    from scipy.spatial.transform import Rotation

    for i, name in enumerate(q.names):
        if seconds and q.times[i] - q.times[0] > seconds:
            return
        yield i, {"t": "ask", "id": i, "time": round(float(q.times[i]), 3),
                  "p": (S @ q.centers[i]).tolist(),
                  "q": Rotation.from_matrix(S @ q.rotations[i] @ S).as_quat().tolist(),
                  "k": list(q.intrinsics), "gen": 0,
                  "cam": {key: q.info.get(key) for key in ("device", "screen_orientation", "transformation")},
                  }, (q.folder.parent / name).read_bytes()


def ask_directly(live, q, seconds):
    for i, header, jpeg in questions(q, seconds):
        start = time.monotonic()
        answer, pose = live.answer(0, header, jpeg)
        yield i, answer, pose, time.monotonic() - start


def ask_over_port(port, q, seconds):
    """Plays the phone in real time: one question at a time, snapshots taken meanwhile are not asked."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        reader, waiting, got = Reader(), None, []

        def listen(until):
            nonlocal waiting
            while (left := until - time.monotonic()) > 0:
                sock.settimeout(left)
                try:
                    data = sock.recv(1 << 16)
                except socket.timeout:
                    return
                if not data:
                    raise ConnectionError("monitor spojenie zavrel")
                for header, blob in reader.feed(data):
                    if header["t"] == "cloud":
                        print(f"body mapy: {len(blob) // 12}")
                    elif header["t"] == "place" and waiting and header["id"] == waiting[0]:
                        got.append((waiting[0], header, None, time.monotonic() - waiting[1]))
                        waiting = None

        listen(time.monotonic() + 1)
        start = time.monotonic() - q.times[0]
        for i, header, jpeg in questions(q, seconds):
            listen(start + q.times[i])
            sock.sendall(encode({"t": "pose", "time": header["time"], "p": header["p"], "q": header["q"],
                                 "tr": "Tracking", "why": "None", "ang": 0.0}))
            if waiting is None:
                waiting = (i, time.monotonic())
                sock.sendall(encode(header, jpeg))
        listen(time.monotonic() + 3)
    return got


def check(work, folder, port=None, seconds=None):
    """A recorded pass against what localize found for it. 0 when they agree, 2 when they do not."""
    work, q = Path(work), read_pass(folder)
    results = work / f"localize-{q.folder.name}" / "results.csv"
    if not results.exists():
        print(f"CHYBA  chýba {results}, najprv pusti frilens_map.py localize", file=sys.stderr)
        return 1
    reference = []
    with open(results, encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            reference.append((np.array([float(row[k]) for k in ("cx", "cy", "cz")]),
                              np.array([float(row[f"r{a}{b}"]) for a in range(3) for b in range(3)]).reshape(3, 3))
                             if row["cx"] else None)
    known = [i for i, pose in enumerate(reference) if pose is not None]
    # Where the map really lies: the fit over the whole pass, against which one answer is judged.
    G, t, _ = ransac_yaw(np.array([reference[i][0] for i in known]), q.centers[known])

    if port:
        live, answers = None, list(ask_over_port(port, q, seconds))
    else:
        live = Live(work)
        answers = list(ask_directly(live, q, seconds))
    asked = [i for i, *_ in answers]
    if not asked:
        print("CHYBA  neprišla ani jedna odpoveď", file=sys.stderr)
        return 1
    found = [(i, a) for i, a, *_ in answers if a["ok"]]
    share = len(found) / len(asked)
    share_before = np.mean([reference[i] is not None for i in asked])
    took = np.array([s for *_, s in answers[2:] or answers])     # the first ones warm the GPU up
    checks = [("nájdených", f"{len(found)}/{len(asked)} ({share:.0%}), localize {share_before:.0%}",
               "rozdiel do 5 bodov", abs(share - share_before) <= 0.05),
              ("čas odpovede", f"medián {np.median(took):.2f} s, 90. percentil {np.percentile(took, 90):.2f} s",
               "medián do 2 s", np.median(took) <= 2)]
    if live:
        offset = live.offset(camera_key(q.info))
        pick = lambda poses: evaluate(q.centers[asked], [q.rotations[i] for i in asked], offset, poses, False)
        now, before = pick([pose for _, _, pose, _ in answers]), pick([reference[i] for i in asked])
        checks.append(("medián zvyšku po fite", f"{now['error_m'][0] * 100:.1f} cm, {now['error_deg'][0]:.2f}°, "
                       f"localize {before['error_m'][0] * 100:.1f} cm, {before['error_deg'][0]:.2f}°",
                       "rozdiel do 1 cm", abs(now["error_m"][0] - before["error_m"][0]) <= 0.01))
    if found:
        off = []
        for i, a in found:
            shown = turn(math.degrees(2 * math.atan2(a["q"][1], a["q"][3])))
            ahead = q.centers[i] + 3 * q.forwards[i]
            off.append(np.linalg.norm(shown @ G.T @ (ahead - t) + S @ np.array(a["p"]) - ahead) * 100)
        checks.append(("prekryv 3 m pred kamerou", f"medián {np.median(off):.1f} cm, 95. percentil "
                       f"{np.percentile(off, 95):.1f} cm, nad 50 cm {np.mean(np.array(off) > 50):.1%}",
                       "medián do 15 cm", np.median(off) <= 15))
    for name, value, limit, ok in checks:
        print(f"{'ok   ' if ok else 'CHYBA'}  {name}: {value} ({limit})")
    if port:
        taken = sum(1 for at in q.times if not seconds or at - q.times[0] <= seconds)
        print(f"       pýtal sa na {len(asked)} z {taken} snímok, pri ostatných ešte čakal na odpoveď")
    return 0 if all(ok for *_, ok in checks) else 2


# --- selftest ----------------------------------------------------------------------


def check_placement(check):
    from scipy.spatial.transform import Rotation

    def near(a, b):
        return abs((a - b + 180) % 360 - 180) < 1e-6

    rng = np.random.default_rng(3)
    G, shift = turn(137.0), np.array([2.0, -0.4, 5.0])
    check("smer: turn a heading sú opačné", near(heading(turn(-71.5)), -71.5))
    placer, poses = Placer(), []
    for _ in range(3):
        map_R, map_c = Rotation.random(random_state=rng).as_matrix(), rng.normal(size=3)
        poses.append((G @ map_c + shift, G @ map_R, map_c, map_R))
    degrees, t = placer.add(0, *poses[0])
    check("poloha: stačí jedna odpoveď", near(degrees, 137) and np.allclose(t, shift))
    placer.add(0, *poses[1])
    wrong = (poses[2][0] + [9, 0, 4], turn(80) @ poses[2][1], *poses[2][2:])
    degrees, t = placer.add(0, *wrong)
    check("poloha: jeden omyl z troch prekryv neposunie", near(degrees, 137) and np.allclose(t, shift))
    moved = turn(-20.0)
    degrees, t = placer.add(1, moved @ poses[0][0], moved @ poses[0][1], *poses[0][2:])
    check("poloha: po skoku ARCore platí hneď nová", near(degrees, 117) and np.allclose(t, moved @ shift))
    placer = Placer()
    for h in (179.0, -179.0, 180.0):
        degrees, _ = placer.add(0, np.zeros(3), turn(h), np.zeros(3), np.eye(3))
    check("poloha: medián smerov cez ±180°", near(degrees, 180))


def check_cloud(check):
    xyz = np.array([[0.01, 0, 0], [0.02, 0, 0], [1, 1, 1], [2, 2, 2]])
    check("body: z kocky ostane najvidenejší, potom podľa počtu snímok",
          np.array_equal(thin_cloud(xyz, [3, 9, 5, 7], limit=2), xyz[[1, 3]]))


class FakeLocator:
    """A camera the map sees exactly where ARCore has it, turned by 90° and shifted."""
    alignment = {}

    def __init__(self):
        self.gate, self.seen = threading.Event(), []

    def cloud(self):
        return np.ones((5, 3), "<f4")

    def find(self, jpeg, intrinsics):
        self.gate.wait(5)
        self.seen.append(jpeg)
        if jpeg == b"zla":
            raise ValueError("zlá snímka")
        if jpeg == b"stena":
            return None, 12
        return (np.array([1.0, 2.0, 3.0]), np.eye(3)), 400


def check_answers(check):
    from frilens_map import quat_to_matrix

    fake = FakeLocator()
    live = Live(".", fake)
    live.offsets[(None, None, None)] = np.eye(3)
    here, phone = socket.socketpair()
    phone.settimeout(5)
    reader, inbox = Reader(), []

    def receive():
        while not inbox:
            inbox.extend(reader.feed(phone.recv(1 << 16)))
        return inbox.pop(0)

    header = {"t": "ask", "time": 1.0, "p": [4.0, 5.0, 6.0], "q": [0, 0, 0, 1], "k": [1, 1, 0, 0], "gen": 0, "cam": {}}
    live.connected(here)
    first, blob = receive()
    check("odpovede: po pripojení prídu body mapy", first["t"] == "cloud" and len(blob) == 60)
    live.ask({**header, "id": 1}, b"prva")
    time.sleep(0.1)     # the worker holds the first question, the next two queue up
    live.ask({**header, "id": 2}, b"druha")
    live.ask({**header, "id": 3}, b"tretia")
    fake.gate.set()
    first, second = receive()[0], receive()[0]
    check("odpovede: z čakajúcich otázok sa počíta len najnovšia",
          [first["id"], second["id"]] == [1, 3] and fake.seen == [b"prva", b"tretia"])
    # The map point under the camera has to land on the camera, in Unity's own arithmetic.
    lands = quat_to_matrix(first["q"]) @ (S @ np.array([1.0, 2.0, 3.0])) + first["p"]
    check("odpovede: bod mapy padne v osiach Unity na telefón", np.allclose(lands, header["p"], atol=1e-3))
    live.ask({**header, "id": 4}, b"stena")
    missed = receive()[0]
    check("odpovede: nenájdená snímka nedá polohu", not missed["ok"] and missed["inl"] == 12 and "p" not in missed)
    live.ask({**header, "id": 5}, b"zla")
    broken = receive()[0]
    live.ask({**header, "id": 6}, b"dalsia")
    check("odpovede: chyba jednej otázky ďalšie nezastaví", not broken["ok"] and receive()[0]["ok"])
    time.sleep(0.05)
    done = live.drain()
    check("odpovede: monitor dostane všetky aj s chybou",
          [a["id"] for _, a, _, _ in done] == [1, 3, 4, 5, 6] and "zlá snímka" in done[3][3])
    check("odpovede: riadok stavu", live.line().startswith("400 bodov"))
    phone.close()
    live.ask({**header, "id": 7}, b"po odpojeni")
    live.ask({**header, "id": 8}, b"po odpojeni")
    time.sleep(0.2)
    check("odpovede: odpojený kábel vlákno nezhodí", any(a["id"] == 8 for _, a, _, _ in live.drain()))
    here.close()


SELFTESTS = (check_placement, check_cloud, check_answers)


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

    parser = argparse.ArgumentParser(description="Živá poloha z obrazu; na test spúšťa frilens_monitor.py live --locate.")
    parser.add_argument("--selftest", action="store_true", help="overí logiku bez hloc a bez telefónu")
    sub = parser.add_subparsers(dest="command")
    replay = sub.add_parser("check", help="nahraný prechod namiesto telefónu, porovná s localize")
    replay.add_argument("map", help="výstup build (…-hloc)")
    replay.add_argument("folder", help="priečinok frilens-…-mapN, ktorý už prešiel cez localize")
    replay.add_argument("--port", type=int, nargs="?", const=PORT,
                        help="pýta sa bežiaceho monitora v reálnom čase ako telefón")
    replay.add_argument("--seconds", type=float, help="len začiatok prechodu")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.command == "check":
        return check(args.map, args.folder, args.port, args.seconds)
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

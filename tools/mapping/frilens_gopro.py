"""Turn the GoPro video of a mapping pass into a pass folder frilens_map.py builds a map from.

The phone gives the poses (poses.csv: ARCore, every frame), the GoPro the pictures. The clocks
meet through rotation: the size of the GoPro's gyro rate against the phone's rotation rate, which
does not depend on how the GoPro sits on the holder. docs/2026-12-13-navrh-gopro.md

    py tools\\mapping\\frilens_gopro.py <...\\frilens-…-mapN>    →  frilens-…-mapN-gopro\\
    py tools\\mapping\\frilens_gopro.py --selftest
"""
import argparse
import csv
import json
import math
import struct
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from gopro import chapter_key

HZ = 100.0              # the grid both rotation rates are resampled to
SMOOTH_S = 0.2          # box filter: the phone's poses come at 25–30 Hz, the gyro at 200 (0.1 s: 0.88, 0.2 s: 0.92 on the first pass)
SEARCH_S = 5.0          # around the time the monitor saw the GoPro start
EDGE_S = 30.0           # what sync.png shows of the start and the end
WINDOW_S, WINDOW_STEP_S = 30.0, 15.0   # local offsets along the pass, for the drift of the clocks
WINDOW_MIN = 0.85       # a window counts only when it matches this well
MAX_RATE = 10.0         # rad/s; faster "turns" are ARCore relocalising, not the hand (first pass: 74 rad/s)
MAX_GAP_S = 0.2
MIN_CORRELATION = 0.8   # to be checked on the one-minute test
MAX_DRIFT = 200e-6
STEP_M, STEP_DEG = 0.30, 10.0   # the same trigger as MappingCapture
PICK_S = 0.3            # the sharpest frame this long after the trigger
# The phone held upright stores its snapshots turned 90° (camera_roll ≈ 90° in build), the GoPro
# on its side records upright. SuperPoint and LightGlue do not cope with that: 21 matches between
# a phone snapshot and a GoPro frame of the same moment, 591 with the frame turned like this.
TURN = cv2.ROTATE_90_COUNTERCLOCKWISE
FRAMES_HEADER = "idx,time_s,file,tracking,px,py,pz,qx,qy,qz,qw,fx,fy,cx,cy,w,h,ang_speed_dps"
GPMF_TYPES = {"b": "b", "B": "B", "s": "h", "S": "H", "l": "i", "L": "I", "f": "f", "d": "d"}


def gpmf_gyro(payload):
    """Gyro samples (rad/s, n × 3) of one GPMF payload: GYRO divided by the SCAL of its stream."""
    out = []

    def walk(buf, scale):
        i = 0
        while i + 8 <= len(buf):
            key, typ, size = buf[i:i + 4], chr(buf[i + 4]), buf[i + 5]
            n = size * struct.unpack(">H", buf[i + 6:i + 8])[0]
            data = buf[i + 8:i + 8 + n]
            i += 8 + ((n + 3) & ~3)
            if typ == "\0":
                walk(data, [1.0])  # nested; every STRM has its own SCAL
            elif key == b"SCAL" and typ in GPMF_TYPES:
                c = GPMF_TYPES[typ]
                scale[:] = struct.unpack(f">{n // struct.calcsize(c)}{c}", data)
            elif key == b"GYRO" and typ == "s":
                out.append(np.frombuffer(data, ">i2").reshape(-1, 3) / np.asarray(scale, float))

    walk(payload, [1.0])
    return np.concatenate(out) if out else np.zeros((0, 3))


def probe(path, *args):
    return json.loads(subprocess.run(["ffprobe", "-v", "error", "-of", "json", *args, str(path)],
                                     capture_output=True, text=True, check=True).stdout)


def video_gyro(chapters):
    """(video time, |gyro| rad/s) over all chapters back to back, and each chapter's start time."""
    times, rates, starts, offset = [], [], [], 0.0
    for path in chapters:
        streams = probe(path, "-show_streams")["streams"]
        gpmd = next(s["index"] for s in streams if s.get("codec_tag_string") == "gpmd")
        video = next(s for s in streams if s["codec_type"] == "video")
        packets = probe(path, "-select_streams", str(gpmd), "-show_packets")["packets"]
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", f"0:{gpmd}", "-c", "copy",
                              "-f", "data", "-"], capture_output=True, check=True).stdout
        at = 0
        for packet in packets:
            size = int(packet["size"])
            gyro = gpmf_gyro(raw[at:at + size])
            at += size
            if len(gyro):
                start, length = float(packet["pts_time"]), float(packet["duration_time"])
                times.append(offset + start + length * (np.arange(len(gyro)) + 0.5) / len(gyro))
                rates.append(np.linalg.norm(gyro, axis=1))
        if at != len(raw):
            raise ValueError(f"{path.name}: pakety GPMF ({at} B) nesedia s prúdom ({len(raw)} B)")
        starts.append(offset)
        offset += float(video["duration"])
    return np.concatenate(times), np.concatenate(rates), starts


def read_poses(path):
    """(time, tracking, position n × 3, rotation n × 4 xyzw) from poses.csv."""
    with open(path, encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    t = np.array([float(r["time_s"]) for r in rows])
    ok = np.array([r["tracking"] == "1" for r in rows])
    p = np.array([[float(r[k]) for k in ("px", "py", "pz")] for r in rows])
    q = np.array([[float(r[k]) for k in ("qx", "qy", "qz", "qw")] for r in rows])
    return t, ok, p, q


def phone_rate(t, ok, q):
    """(time, rotation rate rad/s) between neighbouring tracked poses at most MAX_GAP_S apart,
    without the jumps of ARCore faster than MAX_RATE."""
    dt = np.diff(t)
    angle = 2 * np.arccos(np.abs(np.sum(q[1:] * q[:-1], axis=1)).clip(0, 1))
    rate = angle / np.where(dt > 0, dt, 1)
    good = ok[1:] & ok[:-1] & (dt > 0) & (dt <= MAX_GAP_S) & (rate <= MAX_RATE)
    return ((t[1:] + t[:-1]) / 2)[good], rate[good]


def on_grid(t, v, start, end):
    """v resampled at HZ from start to end and box-smoothed; NaN where samples are MAX_GAP_S apart."""
    grid = np.arange(start, end, 1 / HZ)
    out = np.interp(grid, t, v)
    i = np.searchsorted(t, grid).clip(1, len(t) - 1)
    out[(t[i] - t[i - 1] > MAX_GAP_S) | (grid < t[0]) | (grid > t[-1])] = np.nan
    w = max(1, int(round(SMOOTH_S * HZ)))
    kernel = np.ones(w) / w
    have = ~np.isnan(out)
    weight = np.convolve(have, kernel, "same")
    smooth = np.convolve(np.where(have, out, 0.0), kernel, "same") / np.where(weight > 0, weight, 1)
    smooth[~have] = np.nan
    return grid, smooth


def ncc_at(g, p, lag):
    """Normalized correlation of g[k] with p[k + lag] over the samples both have."""
    if lag >= 0:
        a, b = g, p[lag:]
    else:
        a, b = g[-lag:], p
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    m = ~(np.isnan(a) | np.isnan(b))
    if m.sum() < 2 * HZ:
        return -1.0
    a, b = a[m] - a[m].mean(), b[m] - b[m].mean()
    d = math.sqrt(float(a @ a) * float(b @ b))
    return float(a @ b) / d if d > 0 else -1.0


def best_shift(g, g0, p, p0, center, span):
    """The offset a (phone time = video time + a) within center ± span where g and p agree best,
    refined between grid steps by a parabola. g starts at video time g0, p at phone time p0."""
    lags = np.arange(math.floor((g0 + center - span - p0) * HZ), math.ceil((g0 + center + span - p0) * HZ) + 1)
    scores = np.array([ncc_at(g, p, int(lag)) for lag in lags])
    i = int(np.argmax(scores))
    frac = 0.0
    if 0 < i < len(scores) - 1:
        y0, y1, y2 = scores[i - 1:i + 2]
        if y0 - 2 * y1 + y2 < 0:
            frac = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2)
    return (lags[i] + frac) / HZ + p0 - g0, float(scores[i])


def synchronise(tg, rg, tp, rp, a0):
    """t_phone = a + b · t_video from the gyro (tg, rg) and the phone (tp, rp); a0 is a guess
    within SEARCH_S. Returns a, b, the correlation over the pass and the windows
    [(video time, offset, correlation)] the drift of the clocks was fitted to."""
    gv, g = on_grid(tg, rg, tg[0], tg[-1])
    pv, p = on_grid(tp, rp, tp[0], tp[-1])
    a, score = best_shift(g, gv[0], p, pv[0], a0, SEARCH_S)
    size, step = int(WINDOW_S * HZ), int(WINDOW_STEP_S * HZ)
    windows = []
    for lo in range(0, len(g) - size + 1, step):
        shift, s = best_shift(g[lo:lo + size], gv[lo], p, pv[0], a, 0.2)
        if s >= WINDOW_MIN:
            windows.append((float(gv[lo]) + WINDOW_S / 2, shift, s))
    # Only well-matched windows: where the phone stuttered (first pass: 3–7 poses/s when hot)
    # the offset came out 100–190 ms off. The two edges alone gave anything from −26 to −97 ppm.
    if len(windows) < 3 or windows[-1][0] - windows[0][0] < 2 * WINDOW_S:
        return a, 1.0, score, windows  # too short for the clocks to drift apart measurably
    drift, base = np.polyfit([w[0] for w in windows], [w[1] for w in windows], 1)
    return float(base), 1 + float(drift), score, windows

def slerp(q1, q2, u):
    d = float(np.dot(q1, q2))
    if d < 0:
        q2, d = -q2, -d
    if d > 0.9995:
        q = q1 + u * (q2 - q1)
        return q / np.linalg.norm(q)
    theta = math.acos(d)
    return (math.sin((1 - u) * theta) * q1 + math.sin(u * theta) * q2) / math.sin(theta)


def pose_at(t, poses):
    """Position and rotation at phone time t; None outside tracking or across a gap."""
    times, ok, p, q = poses
    i = int(np.searchsorted(times, t))
    if i == 0 or i >= len(times) or not (ok[i - 1] and ok[i]) or times[i] - times[i - 1] > MAX_GAP_S:
        return None
    u = (t - times[i - 1]) / (times[i] - times[i - 1])
    return p[i - 1] + u * (p[i] - p[i - 1]), slerp(q[i - 1], q[i], u)


def turned_deg(q1, q2):
    return math.degrees(2 * math.acos(min(1.0, abs(float(np.dot(q1, q2))))))


def choose(frames, score):
    """From (phone time, position, rotation, payload) in time order: once the camera moved STEP_M or
    turned STEP_DEG since the last kept frame (or at the first), the best-scored of the next PICK_S."""
    last = best = None
    due_at = best_score = 0.0
    for frame in frames:
        t, p, q, payload = frame
        if best is not None:
            if t - due_at <= PICK_S:
                s = score(payload)
                if s > best_score:
                    best, best_score = frame, s
                continue
            yield best
            last, best = best, None
        if last is None or np.linalg.norm(p - last[1]) >= STEP_M or turned_deg(q, last[2]) >= STEP_DEG:
            best, best_score, due_at = frame, score(payload), t
    if best is not None:
        yield best


def video_info(path):
    """(frames, frames per second, width, height) of a chapter's video stream."""
    v = next(s for s in probe(path, "-show_streams")["streams"] if s["codec_type"] == "video")
    num, den = (int(x) for x in v["r_frame_rate"].split("/"))
    return int(v["nb_frames"]), num / den, int(v["width"]), int(v["height"])


def candidates(chapters, starts, a, b, poses, tg, rg, span=(-math.inf, math.inf)):
    """(phone time, position, rotation, (chapter, frame, gyro rate)) of every frame within the
    video-time span that has a pose.
    At 1/100 s the blur comes from turning (walking moves 5 mm), so the gyro scores the frames
    without decoding them: OpenCV decoded this 2.7K HEVC at 20 fps, two hours for 30 minutes."""
    for c, (path, start) in enumerate(zip(chapters, starts)):
        count, fps, _, _ = video_info(path)
        video_t = start + np.arange(count) / fps
        for i, (tv, rate) in enumerate(zip(video_t, np.interp(video_t, tg, rg))):
            pose = pose_at(a + b * tv, poses) if span[0] <= tv <= span[1] else None
            if pose is not None:
                yield a + b * tv, pose[0], pose[1], (c, i, float(rate))


def select_tree(indices):
    """ffmpeg select expression for these frame numbers. Balanced, because ffmpeg refuses a flat
    sum of more than 100 terms (checked: 100 passes, 101 not, a tree of 2 035 passes)."""
    if len(indices) == 1:
        return f"eq(n\\,{indices[0]})"
    m = len(indices) // 2
    return f"({select_tree(indices[:m])}+{select_tree(indices[m:])})"


def extract(path, indices, out):
    """The chosen frames of one chapter at full size, decoded on the GPU (NVDEC, ~140 fps with the
    select filter). shortcut: needs an NVIDIA card; without one drop the -hwaccel options and
    hwdownload (CPU, ~100 fps)."""
    _, _, w, h = video_info(path)
    script = out / "select.txt"  # -/vf reads the filter from a file: it does not fit a command line
    script.write_text(f"select='{select_tree(indices)}',hwdownload,format=nv12", encoding="ascii")
    with open(out / "ffmpeg.log", "ab") as log:
        process = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-hwaccel", "cuda",
                                    "-hwaccel_output_format", "cuda", "-i", str(path), "-map", "0:v",
                                    "-/vf", str(script), "-fps_mode", "passthrough",
                                    "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE, stderr=log)
        try:
            while len(frame := process.stdout.read(w * h * 3)) == w * h * 3:
                yield np.frombuffer(frame, np.uint8).reshape(h, w, 3)
        finally:
            process.stdout.close()
            process.wait()
            script.unlink(missing_ok=True)


def plot_sync(path, tg, rg, tp, rp, a, b):
    """Both rates on the phone's clock: the start, the whole pass and the end, to check by eye."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    phone_t = a + b * tg
    spans = ((phone_t[0], phone_t[0] + EDGE_S), (phone_t[0], phone_t[-1]), (phone_t[-1] - EDGE_S, phone_t[-1]))
    fig, axes = plt.subplots(3, 1, figsize=(14, 9))
    for ax, (lo, hi) in zip(axes, spans):
        m = (phone_t >= lo) & (phone_t <= hi)
        ax.plot(phone_t[m], rg[m], lw=0.5, label="GoPro, gyroskop")
        m = (tp >= lo) & (tp <= hi)
        ax.plot(tp[m], rp[m], lw=0.8, label="telefón, ARCore")
        ax.set_xlim(lo, hi)
        ax.set_ylabel("rad/s")
    axes[0].legend(loc="upper right")
    axes[-1].set_xlabel("čas telefónu (s)")
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def convert(folder):
    info = json.loads((folder / "gopro" / "gopro.json").read_text(encoding="utf-8"))
    chapters = sorted((folder / "gopro").glob("*.MP4"), key=lambda p: chapter_key(p.name))
    if not chapters:
        print(f"CHYBA  v {folder / 'gopro'} nie je žiadne video")
        return 1
    poses = read_poses(folder / "poses.csv")
    tg, rg, starts = video_gyro(chapters)
    tp, rp = phone_rate(poses[0], poses[1], poses[3])
    a0 = info.get("recording_seen_phone_s") or info.get("start_request_phone_s")
    a, b, score, windows = synchronise(tg, rg, tp, rp, a0)

    out = folder.parent / f"{folder.name}-gopro"
    out.mkdir(exist_ok=True)
    spread = float(np.std([w[1] - (a + (b - 1) * w[0]) for w in windows])) if windows else None
    sync = {"a": a, "b": b, "drift_ppm": (b - 1) * 1e6, "correlation": score, "a0": a0,
            "windows": [list(w) for w in windows], "window_spread_s": spread,
            "chapters": [p.name for p in chapters]}
    (out / "sync.json").write_text(json.dumps(sync, indent=2), encoding="utf-8")
    plot_sync(out / "sync.png", tg, rg, tp, rp, a, b)
    print(f"zhoda času: posun {a - a0:+.3f} s od odhadu monitora, korelácia {score:.2f}, rozchod "
          f"{(b - 1) * 1e6:+.1f} ppm z {len(windows)} okien"
          + (f" (rozptyl {spread * 1000:.1f} ms)" if spread is not None else ""), flush=True)
    if score < MIN_CORRELATION or abs(b - 1) > MAX_DRIFT:
        print(f"CHYBA  zhoda času neprešla (korelácia ≥ {MIN_CORRELATION}, rozchod ≤ {MAX_DRIFT * 1e6:.0f} ppm); "
              f"pozri {out / 'sync.png'}")
        return 1

    # The phone's clock is Unity's Time.time, which counts at most 1/3 s for a frame: after the
    # app stutters longer, the offset jumps (first pass: +100 to +190 ms). Only the span the
    # well-matched windows cover is used.
    span = (windows[0][0] - WINDOW_S / 2, windows[-1][0] + WINDOW_S / 2) if windows else (tg[0], tg[-1])
    if span[1] - span[0] < tg[-1] - tg[0] - 1:
        print(f"snímky len z {span[0]:.0f}–{span[1]:.0f} s videa (z {tg[-1]:.0f} s): mimo nesedí zhoda času", flush=True)
    chosen = list(choose(candidates(chapters, starts, a, b, poses, tg, rg, span), lambda payload: -payload[2]))
    print(f"vybraných {len(chosen)} snímok, ťahám ich z videa (kapitol: {len(chapters)})", flush=True)
    count = 0
    with open(out / "frames.csv", "w", encoding="utf-8", newline="") as handle:
        handle.write(FRAMES_HEADER + "\n")
        for c, path in enumerate(chapters):
            mine = [f for f in chosen if f[3][0] == c]
            if not mine:
                continue
            images = extract(path, [f[3][1] for f in mine], out)
            for (t, p, q, (_, _, rate)), image in zip(mine, images):
                image = cv2.rotate(image, TURN)
                name = f"{count:05d}.jpg"
                cv2.imwrite(str(out / name), image, [cv2.IMWRITE_JPEG_QUALITY, 95])
                handle.write(",".join([str(count), f"{t:.4f}", name, "Tracking", *(f"{v:.4f}" for v in p),
                                       *(f"{v:.6f}" for v in q), "0", "0", "0", "0", str(image.shape[1]),
                                       str(image.shape[0]), f"{math.degrees(rate):.1f}"]) + "\n")
                handle.flush()
                count += 1
                if count % 50 == 0:
                    print(f"  {count}/{len(chosen)}", flush=True)
            images.close()  # stops ffmpeg if it still decodes past the last chosen frame
    if count != len(chosen):
        print(f"CHYBA  z videa prišlo {count} z {len(chosen)} snímok; pozri {out / 'ffmpeg.log'}")
        return 1

    frames, fps, w, h = video_info(chapters[0])
    settings = info.get("settings") or {}
    lens = "Linear" if settings.get("121") == 4 else f"objektív {settings.get('121')}"
    capture = {"app": "frilens_gopro.py", "device": f"GoPro {info.get('camera') or 'HERO13 Black'}",
               "log": folder.name.rsplit("-map", 1)[0], "source_pass": folder.name,
               "camera_configuration": f"{w}x{h} {fps:.0f} fps {lens}", "transformation": "None",
               "step_m": STEP_M, "step_deg": STEP_DEG, "pick_s": PICK_S, "settings": settings, "sync": sync}
    (out / "capture.json").write_text(json.dumps(capture, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"hotovo: {count} snímok do {out}\nďalej: py tools\\mapping\\frilens_map.py build \"{out}\"")
    return 0


# --- selftest ------------------------------------------------------------------------


def klv(key, typ, size, repeat, data):
    return key + bytes([ord(typ), size]) + struct.pack(">H", repeat) + data + b"\0" * ((-len(data)) % 4)


def check_gpmf(check):
    gyro = klv(b"SCAL", "s", 2, 1, struct.pack(">h", 10)) + klv(b"GYRO", "s", 6, 2, struct.pack(">6h", 10, 0, 0, 0, 20, 0))
    accl = klv(b"SCAL", "s", 2, 1, struct.pack(">h", 1)) + klv(b"ACCL", "s", 6, 1, struct.pack(">3h", 9, 9, 9))
    streams = klv(b"STRM", "\0", 1, len(gyro), gyro) + klv(b"STRM", "\0", 1, len(accl), accl)
    found = gpmf_gyro(klv(b"DEVC", "\0", 1, len(streams), streams))
    check("gpmf: dve vzorky gyroskopu delené SCAL svojho prúdu",
          found.shape == (2, 3) and np.allclose(found, [[1, 0, 0], [0, 2, 0]]))


def check_phone_rate(check):
    t = np.arange(0, 2, 1 / 30)
    q = np.array([[0.0, math.sin(0.25 * x), 0.0, math.cos(0.25 * x)] for x in t])  # 0.5 rad/s about Y
    ok = np.ones(len(t), bool)
    ok[30] = False
    _, rate = phone_rate(t, ok, q)
    check("telefón: 0,5 rad/s, páry so stratou vynechané", len(rate) == len(t) - 3 and np.allclose(rate, 0.5, atol=1e-6))
    jumped = q.copy()
    jumped[40] = [0.0, math.sin(0.25 * t[40] + 0.5), 0.0, math.cos(0.25 * t[40] + 0.5)]  # 1 rad in one frame
    _, rate = phone_rate(t, np.ones(len(t), bool), jumped)
    check("telefón: skok ARCore nad 10 rad/s vynechaný", len(rate) == len(t) - 3 and rate.max() < 1.0)


def check_sync(check):
    rng = np.random.default_rng(7)
    f, phase, amp = rng.uniform(0.05, 3.0, 12), rng.uniform(0, 2 * np.pi, 12), rng.uniform(0.1, 0.6, 12)

    def rate(t):
        return np.abs(0.3 + (amp[:, None] * np.sin(2 * np.pi * f[:, None] * t + phase[:, None])).sum(0))

    a_true, b_true = 812.345, 1 + 30e-6
    tg = np.arange(0, 1800, 1 / 200)
    rg = rate(a_true + b_true * tg) + rng.normal(0, 0.02, len(tg))
    tp = np.sort(rng.uniform(a_true - 5, a_true + 1805, 1810 * 30))
    rp = rate(tp) + rng.normal(0, 0.02, len(tp))
    a, b, score, windows = synchronise(tg, rg, tp, rp, a_true + 0.7)
    check(f"zhoda času: posun {a - a_true:+.4f} s, rozchod {(b - 1) * 1e6:.1f} ppm z {len(windows)} okien, "
          f"korelácia {score:.2f}", abs(a - a_true) < 0.005 and abs((b - 1) - 30e-6) < 5e-6 and score > 0.9
          and len(windows) > 100)


def check_choose(check):
    frames = [(i / 100, np.array([i / 200, 0.0, 0.0]), np.array([0.0, 0.0, 0.0, 1.0]), {"sharp": (i * 37) % 11})
              for i in range(1000)]  # 10 s at 0.5 m/s
    picked = list(choose(frames, lambda image: image["sharp"]))
    steps = [float(np.linalg.norm(b[1] - a[1])) for a, b in zip(picked, picked[1:])]
    check("výber: najlepšie hodnotený z prvých 0,3 s", picked[0][3]["sharp"] == max(f[3]["sharp"] for f in frames[:31]))
    check(f"výber: {len(picked)} snímok po 0,30 až 0,45 m", 11 <= len(picked) <= 17
          and all(0.3 - 1e-9 <= s <= 0.3 + PICK_S * 0.5 + 0.01 for s in steps))
    q = slerp(np.array([0.0, 0.0, 0.0, 1.0]), np.array([0.0, math.sin(0.5), 0.0, math.cos(0.5)]), 0.5)
    check("výber: slerp v polovici", np.allclose(q, [0.0, math.sin(0.25), 0.0, math.cos(0.25)]))
    check("výber: vyvážený výraz pre ffmpeg", select_tree([1, 2, 3]) == "(eq(n\\,1)+(eq(n\\,2)+eq(n\\,3)))")


SELFTESTS = [check_gpmf, check_phone_rate, check_sync, check_choose]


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
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Video GoPro z mapovacieho prechodu → priečinok snímok pre frilens_map.py.")
    parser.add_argument("folder", nargs="?", help="priečinok prechodu z telefónu (s podpriečinkom gopro)")
    parser.add_argument("--selftest", action="store_true", help="overí logiku bez videa")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if not args.folder:
        parser.print_help()
        return 1
    return convert(Path(args.folder))


if __name__ == "__main__":
    sys.exit(main())

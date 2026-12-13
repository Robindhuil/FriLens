"""GoPro HERO13 over USB (Open GoPro HTTP) for the mapping monitor.

The monitor starts the GoPro with each mapping pass, stops it with the pass and downloads the
video into the pass folder for frilens_gopro.py (docs/2026-12-13-navrh-gopro.md). All requests
run on one thread with short timeouts, so the phone's stream never waits for the camera.
Setting numbers and behaviour were checked on the camera on 2026-12-13.
"""
import http.server
import json
import queue
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# Pro first: in Easy the camera refuses every other setting with an empty available_options.
# 4:3 switches the resolution to 2.7K (2 = 111) by itself, the only one it offers in 4:3, and
# HERO13 keeps frames per second in 234, not in 3. PAL because the mains here are 50 Hz: 100 fps
# at 1/100 s does not flicker under LED lights.
SETTINGS = ((175, 1, "ovládanie Pro"), (134, 1, "PAL"), (108, 0, "pomer 4:3"),
            (234, 2, "100 fps"), (121, 4, "objektív Linear"), (135, 0, "HyperSmooth Off"))
RESOLUTION = 111          # 2.7K 4:3, 2704 × 2028
KEEP_ALIVE_S = 3.0        # what Open GoPro recommends
POLL_S = 2.0
NOT_RECORDING_S = 5.0


def find_camera(addresses=None):
    """The camera at 172.2X.1YZ.51, from the notebook's own address on the USB network."""
    if addresses is None:
        addresses = socket.gethostbyname_ex(socket.gethostname())[2]
    for address in addresses:
        if re.fullmatch(r"172\.2\d\.1\d\d\.\d+", address):
            return address.rsplit(".", 1)[0] + ".51"
    return None


def chapter_key(name):
    """GoPro names chapters GXccnnnn.MP4: video number nnnn, then chapter cc."""
    return name[4:8], name[2:4]


def http_get(base):
    def get(path, timeout=3.0):
        """(HTTP status, parsed JSON or None). Raises OSError when the camera does not answer."""
        try:
            with urllib.request.urlopen(base + path, timeout=timeout) as response:
                status, body = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, body = error.code, error.read()
        try:
            return status, json.loads(body) if body.strip() else {}
        except ValueError:
            return status, None
    return get


def write_info(info):
    folder = Path(info["folder"])
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "gopro.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")


def mmss(seconds):
    return f"{int(seconds // 60):02d}:{int(seconds % 60):02d}"


class GoPro:
    """The camera, driven from the phone's stat messages. Thread-safe entry points: heard, stat,
    drain, line, close. Everything else runs on the GoPro thread (or in tick() in the selftest)."""

    def __init__(self, base, logs, now=time.monotonic):
        self.base = base.rstrip("/")
        self.logs = Path(logs)
        self.get = http_get(self.base)
        self.now = now
        self.alerts = queue.Queue()      # (level, text) for the monitor
        self.connected = False
        self.camera = {}
        self.settings = {}
        self.status = {}
        self.recording_since = None
        self.download = None             # (pass, bytes done, bytes total) while downloading
        self.info = None                 # the pass being recorded, written to gopro.json
        self.start_wait_s = 3.0
        self._commands = queue.Queue()
        self._offset = None              # phone time minus self.now()
        self._map_on = False
        self._start_at = None
        self._before = set()
        self._fails = 0
        self._flags = {}
        self._kept_at = self._polled_at = -1e9
        self._verify_at = None
        self._halt = threading.Event()
        self._thread = None
        self._downloader = None

    # --- called from the monitor's thread ---------------------------------------------

    def heard(self, phone_t):
        """A message from the phone came with this time: keeps the two clocks tied (cable: ms)."""
        self._offset = phone_t - self.now()

    def stat(self, s):
        m = s.get("map") or {}
        on = bool(m.get("on"))
        if on != self._map_on:
            self._map_on = on
            self._commands.put(("start", s.get("log") or "frilens-neznamy", m.get("n")) if on else ("stop",))

    def drain(self):
        out = []
        while True:
            try:
                out.append(self.alerts.get_nowait())
            except queue.Empty:
                return out

    def line(self):
        if not self.connected:
            return "nedostupná"
        parts = []
        if self.download:
            n, done, total = self.download
            parts.append(f"sťahuje prechod {n}, {done / 1e9:.1f} z {total / 1e9:.1f} GB")
        if self.status.get("10") == 1 and self.recording_since is not None:
            parts.append(f"nahráva {mmss(self.now() - self.recording_since)}")
        elif not parts:
            parts.append("pripravená")
        if self.status.get("70") is not None:
            parts.append(f"batéria {self.status['70']} %")
        if self.status.get("54") is not None:
            parts.append(f"{self.status['54'] / 1e6:.1f} GB voľných")
        return " · ".join(parts)

    def start(self):
        self._thread = threading.Thread(target=self._run, name="GoPro", daemon=True)
        self._thread.start()
        return self

    def close(self):
        """Stops the thread, ends a recording still running, waits for the download, hands the
        camera back to its buttons."""
        self._halt.set()
        if self._thread:
            self._thread.join(timeout=10)
        try:
            if self.info is not None:
                self._stop_recording()
            if self._downloader and self._downloader.is_alive():
                print("GoPro: čakám na stiahnutie videa (Ctrl+C preruší, súbory ostanú na karte)", flush=True)
                self._downloader.join()
            self.get("/gopro/camera/control/wired_usb?p=0")
        except OSError:
            pass

    # --- the GoPro thread ---------------------------------------------------------------

    def _run(self):
        while not self._halt.is_set():
            self.tick()
            self._halt.wait(0.2)

    def phone_now(self):
        return None if self._offset is None else self.now() + self._offset

    def tick(self):
        try:
            if not self.connected:
                self._connect()
            while True:
                try:
                    command = self._commands.get_nowait()
                except queue.Empty:
                    break
                if command[0] == "start":
                    self._start(*command[1:])
                else:
                    self._stop_recording()
            now = self.now()
            if self._verify_at is not None and now >= self._verify_at:
                self._verify()
            if now - self._kept_at >= KEEP_ALIVE_S:
                self.get("/gopro/camera/keep_alive")
                self._kept_at = now
            if now - self._polled_at >= POLL_S:
                self._poll()
                self._polled_at = now
            self._fails = 0
            self._flags["gone"] = False
        except OSError as error:  # URLError, timeouts and refused connections
            self._fails += 1
            if self._fails >= 3:
                self.connected = False  # the next answer reconnects and sets everything again
                self._edge("gone", True, "ERROR", f"GoPro nedostupná: {error}")

    def _edge(self, key, bad, level, text):
        """Each warning once per crossing, like the phone's."""
        if bad and not self._flags.get(key):
            self.alerts.put((level, text))
        self._flags[key] = bad

    def _connect(self):
        self.get("/gopro/camera/control/wired_usb?p=1")
        refused = []
        for setting, option, name in SETTINGS:
            code, body = self.get(f"/gopro/camera/setting?setting={setting}&option={option}")
            if code != 200:
                allowed = ", ".join(o.get("display_name", "?") for o in (body or {}).get("available_options", []))
                refused.append(f"{name} (teraz sa dá: {allowed or 'nič'})")
        self.camera = self.get("/gopro/camera/info")[1] or {}
        self.connected = True
        self._verify_at = self.now() + 1.0  # new values show in the state only after 0.5–1 s
        self.alerts.put(("INFO", f"GoPro pripojená: {self.camera.get('model_name', '?')} na {self.base}"))
        if refused:
            self.alerts.put(("WARN", "GoPro odmietla " + "; ".join(refused)))

    def _verify(self):
        self._verify_at = None
        s = (self.get("/gopro/camera/state")[1] or {}).get("settings", {})
        self.settings = {str(k): s.get(str(k)) for k, _, _ in SETTINGS}
        self.settings["2"] = s.get("2")
        wrong = [f"{name} je {s.get(str(k))}" for k, option, name in SETTINGS if s.get(str(k)) != option]
        if s.get("2") != RESOLUTION:
            wrong.append(f"rozlíšenie je {s.get('2')}, nie 2,7K 4:3 ({RESOLUTION})")
        if wrong:
            self.alerts.put(("WARN", "GoPro nemá správne nastavenie: " + ", ".join(wrong)))

    def _poll(self):
        st = (self.get("/gopro/camera/state")[1] or {}).get("status", {})
        self.status = st
        now = self.now()
        recording = st.get("10") == 1
        if recording and self.recording_since is None:
            self.recording_since = now
        if not recording:
            self.recording_since = None
        late = (self._map_on and not recording and self._start_at is not None
                and now - self._start_at > NOT_RECORDING_S)
        self._edge("rec", late, "ERROR", "GoPro nenahráva")
        self._edge("hot", st.get("6") == 1, "WARN", "GoPro sa prehrieva")
        if st.get("54") is not None:
            self._edge("free", st["54"] < 3e6, "WARN", f"na GoPro ostáva {st['54'] / 1e6:.1f} GB")
        if st.get("70") is not None:
            self._edge("bat", st["70"] < 20, "WARN", f"GoPro batéria {st['70']} %")

    def _media(self):
        body = self.get("/gopro/media/list")[1] or {}
        return [{"dir": d["d"], "name": f["n"], "size": int(f.get("s", 0))}
                for d in body.get("media", []) for f in d.get("fs", [])]

    def _start(self, log, n):
        if self.info is not None:
            return
        self._before = {(f["dir"], f["name"]) for f in self._media()}
        self.info = {"camera": self.camera.get("model_name"), "serial": self.camera.get("serial_number"),
                     "firmware": self.camera.get("firmware_version"), "settings": self.settings,
                     "log": log, "pass": n, "folder": str(self.logs / f"{log}-map{n}" / "gopro"),
                     "start_request_phone_s": self.phone_now()}
        self.get("/gopro/camera/shutter/start")
        self._start_at = self.now()
        deadline = time.monotonic() + self.start_wait_s
        while time.monotonic() < deadline:
            if (self.get("/gopro/camera/state")[1] or {}).get("status", {}).get("10") == 1:
                self.info["recording_seen_phone_s"] = self.phone_now()
                self.recording_since = self.now()
                self.alerts.put(("INFO", "GoPro nahráva, kývni"))
                break
            time.sleep(0.05)
        write_info(self.info)

    def _stop_recording(self):
        if self.info is None:
            return
        info, self.info = self.info, None
        self._start_at = None
        info["stop_request_phone_s"] = self.phone_now()
        self.get("/gopro/camera/shutter/stop")
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            st = (self.get("/gopro/camera/state")[1] or {}).get("status", {})
            if st.get("10") == 0 and st.get("8") == 0:
                break
            time.sleep(0.1)
        new = []
        for _ in range(20):  # the list catches up with the stop a moment later
            new = [f for f in self._media()
                   if (f["dir"], f["name"]) not in self._before and f["name"].upper().endswith(".MP4")]
            if new:
                break
            time.sleep(0.25)
        info["files"] = [dict(f, downloaded=False) for f in sorted(new, key=lambda f: chapter_key(f["name"]))]
        write_info(info)
        if not new:
            self.alerts.put(("ERROR", "GoPro po zastavení nemá nový súbor"))
            return
        self._downloader = threading.Thread(target=self._download, args=(info,), name="GoPro download", daemon=True)
        self._downloader.start()

    def _download(self, info):
        folder = Path(info["folder"])
        total = sum(f["size"] for f in info["files"])
        done = 0
        try:
            for f in info["files"]:
                target = folder / f["name"]
                if not (target.exists() and target.stat().st_size == f["size"]):
                    part = target.with_name(target.name + ".part")
                    with urllib.request.urlopen(f"{self.base}/videos/DCIM/{f['dir']}/{f['name']}",
                                                timeout=30) as response, open(part, "wb") as handle:
                        while chunk := response.read(1 << 20):
                            handle.write(chunk)
                            done += len(chunk)
                            self.download = (info["pass"], done, total)
                    if part.stat().st_size != f["size"]:
                        raise OSError(f"{f['name']}: {part.stat().st_size} B namiesto {f['size']} B")
                    part.replace(target)
                else:
                    done += f["size"]
                f["downloaded"] = True
                write_info(info)
            self.alerts.put(("INFO", f"GoPro: prechod {info['pass']} stiahnutý, {total / 1e9:.1f} GB do {folder}"))
        except OSError as error:
            self.alerts.put(("ERROR", f"sťahovanie z GoPro zlyhalo: {error}; súbory sú na karte, mená v gopro.json"))
        finally:
            self.download = None
            write_info(info)


# --- selftest ------------------------------------------------------------------------


def fake_camera():
    """A GoPro on 127.0.0.1 answering the calls above, the way the HERO13 did on 2026-12-13."""
    state = {"settings": {"175": 0, "134": 0, "108": 1, "2": 1, "234": 5, "121": 4, "135": 1},
             "status": {"10": 0, "8": 0, "70": 69, "54": 25_000_000, "6": 0},
             "media": [("100GOPRO", "GX010001.MP4", b"old")], "calls": [], "broken": False}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            q = dict(urllib.parse.parse_qsl(url.query))
            state["calls"].append(self.path)
            s, st = state["settings"], state["status"]
            if url.path == "/gopro/camera/setting":
                if s["175"] == 0 and q["setting"] != "175":
                    return self.reply(403, {"error": 1, "available_options": []})
                s[q["setting"]] = int(q["option"])
                if q["setting"] == "108" and q["option"] == "0":
                    s["2"] = 111
            elif url.path == "/gopro/camera/state":
                return self.reply(200, {"settings": s, "status": st})
            elif url.path == "/gopro/camera/info":
                return self.reply(200, {"model_name": "HERO13 Black", "serial_number": "C3531325298716",
                                        "firmware_version": "H24.01.02.02.00"})
            elif url.path == "/gopro/camera/shutter/start":
                st["10"] = 0 if state["broken"] else 1
            elif url.path == "/gopro/camera/shutter/stop":
                st["10"] = 0
                n = len(state["media"]) + 1
                state["media"] += [("100GOPRO", f"GX01{n:04d}.MP4", b"a" * 1000),
                                   ("100GOPRO", f"GX02{n:04d}.MP4", b"b" * 500),
                                   ("100GOPRO", f"GL01{n:04d}.LRV", b"c")]
            elif url.path == "/gopro/media/list":
                return self.reply(200, {"media": [{"d": "100GOPRO", "fs": [
                    {"n": name, "s": str(len(data))} for _, name, data in state["media"]]}]})
            elif url.path.startswith("/videos/DCIM/"):
                name = url.path.rsplit("/", 1)[1]
                return self.reply(200, next(data for _, n, data in state["media"] if n == name))
            return self.reply(200, {})

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state


def check_gopro(check):
    import tempfile

    check("gopro: adresa z USB siete", find_camera(["192.168.1.216", "172.27.116.53"]) == "172.27.116.51")
    check("gopro: bez USB siete nič", find_camera(["192.168.1.216"]) is None)
    check("gopro: kapitoly podľa čísla videa", sorted(["GX020007.MP4", "GX010007.MP4", "GX010006.MP4"],
                                                      key=chapter_key) == ["GX010006.MP4", "GX010007.MP4", "GX020007.MP4"])
    server, state = fake_camera()
    clock = [100.0]
    with tempfile.TemporaryDirectory() as logs:
        g = GoPro(f"http://127.0.0.1:{server.server_address[1]}", logs, now=lambda: clock[0])
        g.start_wait_s = 0.5
        g.heard(50.0)  # phone time = clock − 50
        g.tick()
        calls = [c for c in state["calls"] if c.startswith("/gopro/camera/setting")]
        check("gopro: Pro je prvé nastavenie", calls[0].endswith("setting=175&option=1"))
        check("gopro: 4:3 dalo 2,7K a 100 fps", state["settings"]["2"] == 111 and state["settings"]["234"] == 2
              and state["settings"]["135"] == 0 and state["settings"]["134"] == 1)
        clock[0] += 1.5
        g.tick()
        alerts = g.drain()
        check("gopro: pripojená, nastavenia sedia", g.connected and not [a for a in alerts if a[0] != "INFO"])
        check("gopro: stav pripravená", g.line().startswith("pripravená · batéria 69 %"))

        g.stat({"log": "frilens-x", "map": {"on": True, "n": 1}})
        g.tick()
        folder = Path(logs) / "frilens-x-map1" / "gopro"
        info = json.loads((folder / "gopro.json").read_text(encoding="utf-8"))
        check("gopro: zapnutie map spustí nahrávanie", state["status"]["10"] == 1)
        check("gopro: gopro.json má čas telefónu", abs(info["start_request_phone_s"] - 51.5) < 1e-6
              and abs(info["recording_seen_phone_s"] - 51.5) < 1e-6)
        check("gopro: hlási kývnutie", ("INFO", "GoPro nahráva, kývni") in g.drain())

        clock[0] += 60.0
        g.stat({"log": "frilens-x", "map": {"on": False, "n": 1}})
        g.tick()
        g._downloader.join(5)
        info = json.loads((folder / "gopro.json").read_text(encoding="utf-8"))
        check("gopro: obe kapitoly stiahnuté, LRV nie", sorted(p.name for p in folder.iterdir())
              == ["GX010002.MP4", "GX020002.MP4", "gopro.json"])
        check("gopro: súbory v poradí kapitol", [f["name"] for f in info["files"]] == ["GX010002.MP4", "GX020002.MP4"]
              and all(f["downloaded"] for f in info["files"]) and abs(info["stop_request_phone_s"] - 111.5) < 1e-6)
        check("gopro: hlási stiahnutie", any(text.startswith("GoPro: prechod 1 stiahnutý") for _, text in g.drain()))

        state["broken"] = True
        g.stat({"log": "frilens-x", "map": {"on": True, "n": 2}})
        g.tick()
        clock[0] += 6.0
        g.tick()
        check("gopro: varuje, keď nenahráva", ("ERROR", "GoPro nenahráva") in g.drain())
        g.close()
    server.shutdown()

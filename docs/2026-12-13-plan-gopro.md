# Plán implementácie: GoPro HERO13 ako druhá kamera pri mapovaní

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Cieľ:** jeden prechod bytom dá mapu z telefónu aj mapu z GoPro. Appka 0.4.2 zapisuje pózu
každého snímku, monitor ovláda GoPro cez USB a nový skript z videa vyrobí priečinok snímok,
z ktorého `frilens_map.py build` postaví mapu.

**Architektúra:**
- `MappingCapture` pribudne `poses.csv`, kontrola miesta a ukončenie bez čakania.
- Nový modul `tools/mapping/gopro.py` je klient Open GoPro s vlastným vláknom. Monitor mu len
  posiela čas telefónu a správy `stat` a od neho berie varovania a riadok stavu.
- Nový skript `tools/mapping/frilens_gopro.py` prečíta gyroskop z videa (GPMF cez ffmpeg) a
  zladí hodiny s pózami telefónu. Snímky vyberie podľa gyroskopu bez dekódovania, vytiahne ich
  cez ffmpeg na grafickej karte a zapíše v tvare prechodu z telefónu.
- `frilens_map.py` ostáva bez zmeny.

**Technológie:** Unity 6000.4.11f1 (C#), Python 3.12 vo venv `frilens-venv` (numpy, OpenCV 5.1,
matplotlib), ffmpeg/ffprobe 9.1 z winget s NVDEC na RTX 3060 (`-hwaccel cuda`), Open GoPro
HTTP 2.0 cez USB (HERO13 Black, H24.01.02.02.00).

**Spec:** [návrh GoPro ako druhej kamery](2026-12-13-navrh-gopro.md). Čísla nastavení
a správanie kamery sú overené na kamere, viď časť „Overené na kamere“.

**Konvencie:**
- Príkaz `PY` = `& "$env:USERPROFILE\frilens-venv\Scripts\python.exe"`.
- Commity bez traileru `Co-Authored-By`.
- Build si spúšťa Robin cez `FriLens > Build Android 0.4.2-alpha`, nikdy nie cez MCP.
- Push až na otázku.

**Poradie:** úlohy 1–9 musia byť hotové pred minútovým testom (úloha 10) a ten pred dlhým
prechodom bytom.

---

## Súbory

| súbor | čo |
|---|---|
| `Assets/_Game/Scripts/Runtime/MappingCapture.cs` | `poses.csv`, kontrola miesta pri `map-start`, ukončenie bez čakania, `map-busy` |
| `Assets/_Game/Editor/AndroidBuilder.cs` | `Version` 0.4.2-alpha, `VersionCode` 18 |
| `tools/mapping/gopro.py` (nový) | `find_camera`, `chapter_key`, `http_get`, `GoPro`, `fake_camera`, `check_gopro` |
| `tools/mapping/frilens_monitor.py` | `--gopro`, `dispatch`/`receive`/`serve` s `gopro`, `Scene.gopro`, selftesty |
| `tools/mapping/monitor_passes.py` | riadok „GoPro“ v `status_markdown` |
| `tools/mapping/frilens_gopro.py` (nový) | GPMF, otáčanie telefónu, zhoda času, výber snímok, výstup, `sync.png`, selftesty |
| `tools/mapping/README.md`, `CHANGELOG.md` | dokumentácia |
| `docs/2026-12-12-predbezne-vysledky-mapovania.md` | výsledky minútového testu |

---

### Task 1: `poses.csv` v appke

**Files:** Modify `Assets/_Game/Scripts/Runtime/MappingCapture.cs`

Unity tu nemá testy. Overí sa kompiláciou a na telefóne v úlohe 10.

- [ ] **Step 1:** pod `FramesHeader` pridať hlavičku a pod pole `m_Frames` pridať polia:

```csharp
        const string PosesHeader = "time_s,tracking,px,py,pz,qx,qy,qz,qw";
```

```csharp
        StreamWriter m_Poses;
        float m_PoseTime = -1f;  // Time.time of the previous frame: the ARCore frame the transform shows now
        float m_PosesFlushAt;
```

- [ ] **Step 2:** v `Begin()` v bloku `try` otvoriť `poses.csv` hneď za hlavičkou `frames.csv`
  a v `catch` ho zavrieť:

```csharp
                m_Frames.WriteLine(FramesHeader);
                m_Poses = new StreamWriter(Path.Combine(m_Folder, "poses.csv"), false,
                    new UTF8Encoding(false));
                m_Poses.WriteLine(PosesHeader);
```

```csharp
                m_Frames?.Dispose();
                m_Frames = null;
                m_Poses?.Dispose();
                m_Poses = null;
                return;
```

  a pred `m_Jobs = new BlockingCollection<Job>(32);`:

```csharp
            m_PoseTime = -1f;
            m_PosesFlushAt = Time.time + 1f;
```

- [ ] **Step 3:** v `LateUpdate()` hneď za výpočtom `tracking` zapísať riadok:

```csharp
            WritePose(position, rotation, tracking, now);
```

  a pod `LateUpdate` pridať metódu:

```csharp
        void WritePose(Vector3 p, Quaternion q, bool tracking, float now)
        {
            // The transform read now shows the ARCore frame of the previous Unity frame (the same
            // lag the deferred snapshot pose handles), so the row gets that frame's time and
            // poses.csv lines up with frames.csv.
            if (m_PoseTime >= 0f)
                m_Poses.WriteLine(string.Join(",", F(m_PoseTime, 4), tracking ? "1" : "0",
                    F(p.x, 4), F(p.y, 4), F(p.z, 4), F(q.x, 6), F(q.y, 6), F(q.z, 6), F(q.w, 6)));
            m_PoseTime = now;
            if (now >= m_PosesFlushAt)
            {
                m_Poses.Flush();  // a phone in a pocket gets killed without warning
                m_PosesFlushAt = now + 1f;
            }
        }
```

- [ ] **Step 4:** v `End()` za `m_Jobs.CompleteAdding();`:

```csharp
            m_Poses.Dispose();
            m_Poses = null;
```

- [ ] **Step 5:** v Unity počkať na kompiláciu. Console nesmie mať chyby.
- [ ] **Step 6:** `git commit -m "feat(mapping): poses.csv s pózou ARCore z každého snímku"`

---

### Task 2: Kontrola miesta a ukončenie bez čakania

**Files:** Modify `Assets/_Game/Scripts/Runtime/MappingCapture.cs`

- [ ] **Step 1:** konštanta a pole:

```csharp
        const long MinFreeBytes = 1_000_000_000;  // ~3 400 snapshots; the monitor warns at the same mark
```

```csharp
        bool m_Stopping;  // End() returned, the writer still has snapshots to save
```

- [ ] **Step 2:** na začiatok `Begin()` za kontrolu `m_CameraManager == null` pridať:

```csharp
            if (m_Stopping)
            {
                Mark($"map-busy; pass {m_PassCount} still writing {QueueLength} snapshots");
                return;
            }

            var free = PhoneStatus.Read().FreeBytes;
            if (free.HasValue && free.Value < MinFreeBytes)
            {
                Mark($"map-unavailable; free {F(free.Value / 1e9f, 1)} GB");
                return;
            }
```

- [ ] **Step 3:** `End()` sa už nečaká na vlákno. Celá metóda:

```csharp
        void End()
        {
            IsCapturing = false;
            if (m_HasPending)
            {
                m_Pending.Dispose();
                m_HasPending = false;
                Interlocked.Increment(ref m_Failed);
                Interlocked.Exchange(ref m_Busy, 0);
            }
            m_Jobs.CompleteAdding();
            m_Poses.Dispose();
            m_Poses = null;
            // The writer closes frames.csv after its last snapshot; LateUpdate logs map-stop then.
            // Waiting here froze AR for up to 5 s at every stop.
            m_Stopping = true;
        }

        void FinishStop()
        {
            m_Stopping = false;
            m_Worker = null;
            Mark($"map-stop {m_PassCount}; saved {SavedCount} of {SnapshotCount}; failed {m_Failed}");
        }
```

- [ ] **Step 4:** na začiatok `LateUpdate()` (pred `if (!IsCapturing) return;`):

```csharp
            if (m_Stopping && !m_Worker.IsAlive)
                FinishStop();
```

- [ ] **Step 5:** v `Write()` za cyklus `foreach`:

```csharp
            m_Frames.Dispose();  // after the last snapshot; End() no longer waits for this thread
```

- [ ] **Step 6:** `OnDisable` čaká ďalej, lebo appka končí a vlákno na pozadí by frontu zahodilo:

```csharp
        void OnDisable()
        {
            SetCapturing(false);
            if (!m_Stopping)
                return;
            // Closing: wait here, a background thread would drop the queue together with the app.
            if (m_Worker.Join(5000))
                FinishStop();
            else
                Mark("map-writer still busy after 5 s");
        }
```

- [ ] **Step 7:** v Unity počkať na kompiláciu. Console nesmie mať chyby.
- [ ] **Step 8:** `git commit -m "fix(mapping): koniec mapovania nečaká na zápis snímok; map-start kontroluje miesto"`

---

### Task 3: Verzia 0.4.2

**Files:** Modify `Assets/_Game/Editor/AndroidBuilder.cs`, `CHANGELOG.md`

- [ ] **Step 1:** `Version = "0.4.2-alpha"`, `VersionCode = 18`.
- [ ] **Step 2:** v `CHANGELOG.md` nad `## [0.4.1-alpha]`:

```markdown
## [0.4.2-alpha] — nevydané

GoPro HERO13 ako druhá kamera pri mapovaní ([návrh](docs/2026-12-13-navrh-gopro.md)).

### Added

- `poses.csv` v priečinku prechodu: póza ARCore z každého snímku (asi 30 za sekundu), na tých
  istých hodinách a s tým istým posunom o snímok ako `frames.csv`. Slúži na zhodu času
  s GoPro a na pózy jej snímok.

### Changed

- `map-start` sa pod 1 GB voľného miesta na telefóne odmietne (`map-unavailable; free …`).
- `map-start` počas dopisovania predošlého prechodu sa odmietne (`map-busy`).

### Fixed

- Vypnutie `map` už nezastaví AR až na 5 s, kým sa dopíšu snímky z fronty. `map-stop` sa
  zapíše, keď je zápis naozaj hotový.
```

- [ ] **Step 3:** `git commit -m "chore: verzia 0.4.2-alpha"`
- [ ] **Step 4:** povedať Robinovi, že build 0.4.2 je pripravený (`FriLens > Build Android
  0.4.2-alpha`). Build počká do úlohy 10, appka sa dá testovať aj skôr.

---

### Task 4: `gopro.py`, klient Open GoPro

**Files:** Create `tools/mapping/gopro.py`

- [ ] **Step 1:** celý súbor:

```python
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
```

- [ ] **Step 2:** `PY -c "import sys; sys.path.insert(0, 'tools/mapping'); import gopro; r=[]; gopro.check_gopro(lambda n, ok: r.append((n, ok))); print([n for n, ok in r if not ok], len(r))"`
  → `[] 14`
- [ ] **Step 3:** `git commit -m "feat(mapping): gopro.py, ovládanie GoPro HERO13 cez Open GoPro po USB"`

---

### Task 5: Monitor ovláda GoPro

**Files:** Modify `tools/mapping/frilens_monitor.py`, `tools/mapping/monitor_passes.py`

- [ ] **Step 1: Kontroly.** Do `check_passes` za kontrolu „stav: nemapuje“:

```python
    check("stav: riadok GoPro", "| GoPro | nahráva 00:12 · batéria 69 % |"
          in status_markdown({"coverage": (0, 0, 0, 0), "gopro": "nahráva 00:12 · batéria 69 %"}))
```

  Za `check_session` pridať novú skupinu:

```python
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
```

  `SELFTESTS` doplniť o `check_gopro_link, check_gopro` a k importom pridať:

```python
from gopro import GoPro, check_gopro, find_camera  # noqa: E402
```

- [ ] **Step 2:** `PY tools\mapping\frilens_monitor.py --selftest` → chyby v nových kontrolách
  (`status_markdown` nepozná `gopro`, `dispatch()` neberie 6 argumentov).

- [ ] **Step 3:** `monitor_passes.status_markdown`, za riadok `kábel`:

```python
    if f.get("gopro"):
        rows.append(("GoPro", f["gopro"]))
```

- [ ] **Step 4:** `Scene.__init__`, pred `self._start(rrd_path)`:

```python
        self.gopro = None  # gopro.GoPro when the monitor drives a camera
```

  a v `status_fields` do slovníka `f`:

```python
             "gopro": self.gopro.line() if self.gopro else None,
```

- [ ] **Step 5:** `dispatch` dostane `gopro=None`. Za `counts[kind] = …`:

```python
    if gopro is not None:
        gopro.heard(t)
        if kind == "stat":
            gopro.stat(header)
```

  a pred cyklus `for level, text in found:`:

```python
    if gopro is not None:
        found = [*found, *gopro.drain()]
```

  `receive(connection, scene, alerts, counts, gopro=None)` volá
  `dispatch(scene, alerts, header, blob, counts, gopro)`.
  `serve(scene, server, alerts, adb=None, once=False, counts=None, gopro=None)` volá
  `receive(connection, scene, alerts, counts, gopro)`.

- [ ] **Step 6:** `main`, voľba a zapojenie pri `live`:

```python
    live.add_argument("--gopro", nargs="?", const="auto", metavar="IP",
                      help="ovláda GoPro cez USB s každým prechodom; bez IP ju nájde sama")
```

```python
        scene = Scene(rrd_path=rrd)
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
            serve(scene, listen(args.port), Alerts(blur=args.blur), adb=adb, gopro=gopro)
        except KeyboardInterrupt:
            pass
        finally:
            if gopro:
                gopro.close()
            scene.close()
            print(f"záznam {rrd}")
        return 0
```

- [ ] **Step 7:** `PY tools\mapping\frilens_monitor.py --selftest` → všetky kontroly prešli
  (doterajších 68 + 1 v `check_passes` + 3 v `check_gopro_link` + 14 v `check_gopro` = 86).
- [ ] **Step 8: Skúška s kamerou** (GoPro na kábli, telefón netreba):
  `PY tools\mapping\frilens_monitor.py live --gopro`. Výpis musí ukázať `GoPro na 172.27.116.51`.
  Varovania až po pripojení telefónu ukážu „GoPro pripojená“ a žiadne „nemá správne
  nastavenie“. Ctrl+C a potom musí byť GoPro znova ovládateľná tlačidlami.
- [ ] **Step 9:** `git commit -m "feat(mapping): monitor --gopro spúšťa a zastavuje GoPro s prechodom a sťahuje video"`

---

### Task 6: `frilens_gopro.py`, gyroskop z videa

**Files:** Create `tools/mapping/frilens_gopro.py`

- [ ] **Step 1:** začiatok súboru, GPMF a pózy telefónu:

```python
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
SMOOTH_S = 0.1          # box filter: the phone's poses come at 25–30 Hz, the gyro at 200
SEARCH_S = 5.0          # around the time the monitor saw the GoPro start
EDGE_S = 30.0           # the wiggles at the start and at the end
MAX_GAP_S = 0.2
MIN_CORRELATION = 0.8   # to be checked on the one-minute test
MAX_DRIFT = 200e-6
STEP_M, STEP_DEG = 0.30, 10.0   # the same trigger as MappingCapture
PICK_S = 0.3            # the sharpest frame this long after the trigger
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
    """(time, rotation rate rad/s) between neighbouring tracked poses at most MAX_GAP_S apart."""
    dt = np.diff(t)
    good = ok[1:] & ok[:-1] & (dt > 0) & (dt <= MAX_GAP_S)
    angle = 2 * np.arccos(np.abs(np.sum(q[1:] * q[:-1], axis=1)).clip(0, 1))
    return ((t[1:] + t[:-1]) / 2)[good], (angle / np.where(dt > 0, dt, 1))[good]
```

  a na koniec súboru selftest a vstup:

```python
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


SELFTESTS = [check_gpmf, check_phone_rate]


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
```

- [ ] **Step 2:** `PY tools\mapping\frilens_gopro.py --selftest` → `2/2 kontrol prešlo`.
  `convert` ešte neexistuje, ale volá sa len s priečinkom.
- [ ] **Step 3: Skúška na skutočnom klipe.** Zo zálohy skúšobného klipu z 2026-12-13:

```powershell
PY -c "import sys; sys.path.insert(0, 'tools/mapping'); from pathlib import Path; import frilens_gopro as g; t, r, s = g.video_gyro([Path(r'C:\Users\robob\AppData\Local\Temp\claude\s\504029556844\scratchpad\gopro_klip\GX010265.MP4')]); print(len(t), round(len(t) / t[-1]), s)"
```

  Výsledok má byť približne `2158 201 [0.0]`. Keď záloha už neexistuje, nahrať ľubovoľný
  krátky klip cez `frilens_monitor.py live --gopro` alebo ručne.
- [ ] **Step 4:** `git commit -m "feat(mapping): frilens_gopro.py číta gyroskop z GPMF a otáčanie z poses.csv"`

---

### Task 7: Zhoda času

**Files:** Modify `tools/mapping/frilens_gopro.py`

- [ ] **Step 1: Kontrola** — pred `SELFTESTS`:

```python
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
    a, b, score, edges = synchronise(tg, rg, tp, rp, a_true + 0.7)
    check(f"zhoda času: posun {a - a_true:+.4f} s, rozchod {(b - 1) * 1e6:.1f} ppm, korelácia {score:.2f}",
          abs(a - a_true) < 0.005 and abs((b - 1) - 30e-6) < 5e-6 and score > 0.9 and min(edges) > 0.9)
```

  a `SELFTESTS = [check_gpmf, check_phone_rate, check_sync]`.
- [ ] **Step 2:** selftest → `check_sync spadol: NameError … 'synchronise'`
- [ ] **Step 3:** za `phone_rate`:

```python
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
    within SEARCH_S. Returns a, b, the correlation over the pass and those of the two edges."""
    gv, g = on_grid(tg, rg, tg[0], tg[-1])
    pv, p = on_grid(tp, rp, tp[0], tp[-1])
    a, score = best_shift(g, gv[0], p, pv[0], a0, SEARCH_S)
    if gv[-1] - gv[0] < 3 * EDGE_S:  # too short for the clocks to drift apart measurably
        return a, 1.0, score, (score, score)
    edges = []
    for lo in (0, len(g) - int(EDGE_S * HZ)):
        part = slice(lo, lo + int(EDGE_S * HZ))
        shift, s = best_shift(g[part], gv[lo], p, pv[0], a, 0.2)
        edges.append((gv[lo] + EDGE_S / 2, shift, s))
    (t1, o1, s1), (t2, o2, s2) = edges
    drift = (o2 - o1) / (t2 - t1)
    return o1 - drift * t1, 1 + drift, score, (s1, s2)
```

- [ ] **Step 4:** selftest → `3/3 kontrol prešlo`. Ak posun nesedí na 5 ms, overiť znamienko
  v `best_shift`: platí `lag = (g0 + a − p0) · HZ`.
- [ ] **Step 5:** `git commit -m "feat(mapping): zhoda času GoPro a telefónu z gyroskopu, posun aj rozchod hodín"`

---

### Task 8: Výber snímok a výstup

**Files:** Modify `tools/mapping/frilens_gopro.py`

- [ ] **Step 1: Kontrola** — pred `SELFTESTS`:

```python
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
```

  a `SELFTESTS = [check_gpmf, check_phone_rate, check_sync, check_choose]`.
- [ ] **Step 2:** selftest → `check_choose spadol: NameError … 'choose'`
- [ ] **Step 3:** za `synchronise`:

```python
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


def candidates(chapters, starts, a, b, poses, tg, rg):
    """(phone time, position, rotation, (chapter, frame, gyro rate)) of every frame that has a pose.
    At 1/100 s the blur comes from turning (walking moves 5 mm), so the gyro scores the frames
    without decoding them: OpenCV decoded this 2.7K HEVC at 20 fps, two hours for 30 minutes."""
    for c, (path, start) in enumerate(zip(chapters, starts)):
        count, fps, _, _ = video_info(path)
        video_t = start + np.arange(count) / fps
        for i, (tv, rate) in enumerate(zip(video_t, np.interp(video_t, tg, rg))):
            pose = pose_at(a + b * tv, poses)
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
    a, b, score, edges = synchronise(tg, rg, tp, rp, a0)

    out = folder.parent / f"{folder.name}-gopro"
    out.mkdir(exist_ok=True)
    sync = {"a": a, "b": b, "drift_ppm": (b - 1) * 1e6, "correlation": score, "edge_correlations": list(edges),
            "a0": a0, "chapters": [p.name for p in chapters]}
    (out / "sync.json").write_text(json.dumps(sync, indent=2), encoding="utf-8")
    plot_sync(out / "sync.png", tg, rg, tp, rp, a, b)
    print(f"zhoda času: posun {a - a0:+.3f} s od odhadu monitora, rozchod {(b - 1) * 1e6:+.1f} ppm, "
          f"korelácia {score:.2f} (začiatok {edges[0]:.2f}, koniec {edges[1]:.2f})", flush=True)
    if score < MIN_CORRELATION or abs(b - 1) > MAX_DRIFT:
        print(f"CHYBA  zhoda času neprešla (korelácia ≥ {MIN_CORRELATION}, rozchod ≤ {MAX_DRIFT * 1e6:.0f} ppm); "
              f"pozri {out / 'sync.png'}")
        return 1

    chosen = list(choose(candidates(chapters, starts, a, b, poses, tg, rg), lambda payload: -payload[2]))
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
```

- [ ] **Step 4:** selftest → `7/7 kontrol prešlo`.
- [ ] **Step 5: Celý prevod na skutočnom klipe.** Kód tejto úlohy bol pri písaní plánu
  overený nanečisto. Bol to skúšobný klip, k nemu `poses.csv` vyrobené z jeho vlastného
  gyroskopu a hodiny telefónu posunuté o 500 s. Výsledok: posun 499,994 s, korelácia 1,00,
  16 snímok 2704 × 2028 a `frilens_map.read_pass` ich prečíta. Pri implementácii stačí
  zopakovať selftest. Skutočný test s telefónom je úloha 10.
- [ ] **Step 6:** `git commit -m "feat(mapping): frilens_gopro.py vyberá snímky z videa a zapisuje prechod pre build"`

---

### Task 9: Dokumentácia

**Files:** Modify `tools/mapping/README.md`, `CHANGELOG.md`

- [ ] **Step 1:** `tools/mapping/README.md`, nová časť „GoPro ako druhá kamera“. Obsah je postup
  zo specu (časť 3, šesť krokov) a tieto príkazy:

```powershell
PY tools\mapping\frilens_monitor.py live --gopro
PY tools\mapping\frilens_gopro.py "$env:USERPROFILE\Documents\Robin\unity\frilens\logs\frilens-…-map1"
PY tools\mapping\frilens_map.py build "$env:USERPROFILE\Documents\Robin\unity\frilens\logs\frilens-…-map1-gopro"
```

  Pridať aj to, čo z videa vznikne (`sync.json`, `sync.png`, snímky, `frames.csv`
  s nulovými `fx…cy`). Pridať, že ffmpeg je z winget (`winget install Gyan.FFmpeg`), že
  ťahanie snímok potrebuje kartu NVIDIA (NVDEC) a že 30-minútový prechod trvá okolo
  20 minút.
- [ ] **Step 2:** `CHANGELOG.md`, sekcia 0.4.2, `### Added`:

```markdown
- `frilens_monitor.py live --gopro`: monitor ovláda GoPro HERO13 cez USB (Open GoPro). Pri
  pripojení ju prepne na Pro, PAL, 2,7K 4:3, 100 fps, Linear, HyperSmooth Off a nastavenia
  prečíta späť. Nahrávanie spúšťa a zastavuje s `map`, video stiahne do
  `<prechod>\gopro\` spolu s `gopro.json` (časy telefónu). V stave pribudol riadok GoPro
  a varovania „GoPro nenahráva“, „nedostupná“, prehriatie, miesto a batéria.
- `frilens_gopro.py`: z videa GoPro a `poses.csv` vyrobí prechod `<prechod>-gopro` pre
  `frilens_map.py build`. Zhoda času krížovou koreláciou veľkosti uhlovej rýchlosti
  (gyroskop z GPMF proti ARCore). Po 30 cm alebo 10° vyberie snímok, pri ktorom sa GoPro
  najmenej otáčala, a vytiahne ho cez ffmpeg na grafickej karte.
```

- [ ] **Step 3:** `git commit -m "docs(mapping): GoPro v README nástrojov a v CHANGELOG"`
- [ ] **Step 4:** board: karta *Ukončenie mapovania bez blokovania hlavného vlákna* ide do
  `Hotové` až po úlohe 10 (overené na telefóne). Karta *Miesto na telefóne: kontrola pri
  map-start a čistenie stiahnutých prechodov* ostáva v Backlogu, lebo čistenie sa nerobilo.

---

### Task 10: Minútový test v obývačke

Robí Robin s telefónom a GoPro na držiaku, notebook s monitorom. Build 0.4.2 spustí Robin.

- [ ] **Step 1:** `FriLens > Build Android 0.4.2-alpha`, nainštalovať na Note 10 Pro.
- [ ] **Step 2:** `PY tools\mapping\frilens_monitor.py live --gopro`, telefón na kábli.
  V stave „GoPro: pripravená · batéria … · … GB voľných“ a vo varovaniach žiadne
  „nemá správne nastavenie“.
- [ ] **Step 3:** zapnúť `map`, počkať na „GoPro nahráva, kývni“, kývnutie 3–5 s, minútu
  skenovať obývačku, kývnutie, vypnúť `map`. Počkať na „GoPro: prechod 1 stiahnutý“.
  Zapísať, ako dlho trvalo sťahovanie a koľko MB malo video.
- [ ] **Step 4:** `powershell -ExecutionPolicy Bypass -File tools\pull-logs.ps1`. V priečinku
  prechodu sú `poses.csv`, `frames.csv`, snímky a `gopro\` s videom a `gopro.json`.
- [ ] **Step 5:** `poses.csv` má 25 až 30 riadkov za sekundu a časy pokrývajú `frames.csv`:

```powershell
PY -c "import csv,sys; r=list(csv.DictReader(open(sys.argv[1]))); f=list(csv.DictReader(open(sys.argv[2]))); t=[float(x['time_s']) for x in r]; print(len(r)/(t[-1]-t[0]), t[0], t[-1], f[0]['time_s'], f[-1]['time_s'])" "<prechod>\poses.csv" "<prechod>\frames.csv"
```

- [ ] **Step 6:** `PY tools\mapping\frilens_gopro.py "<prechod>"` musí prejsť: korelácia aspoň
  0,8 a `sync.png` musí sedieť na oko (vrcholy kývnutí sa prekrývajú). Zapísať posun od odhadu
  monitora, koreláciu, počet snímok a čas behu. Pozrieť niekoľko snímok, či nie sú rozmazané
  a či sedia k miestu na trase.
- [ ] **Step 7:** `PY tools\mapping\frilens_map.py build "<prechod>-gopro"` a pre porovnanie
  `build "<prechod>"`. Zapísať zaradené snímky, kúsky, reprojekčnú chybu, chybu voči ARCore,
  `camera_roll_deg` a čas.
- [ ] **Step 8:** výsledky ako nová časť „GoPro: minútový test“ do
  `docs/2026-12-12-predbezne-vysledky-mapovania.md`. Ak korelácia vyšla inak ako 0,8, upraviť
  `MIN_CORRELATION` a dôvod zapísať do specu. Commit
  `docs(mapping): minútový test GoPro`, karta *Ukončenie mapovania bez blokovania* do
  `Hotové` a riadok v CHANGELOG je už z úlohy 3.
- [ ] **Step 9:** ak všetko prešlo, je pripravený dlhý prechod bytom (dva prechody s presahom,
  spec časť 5).

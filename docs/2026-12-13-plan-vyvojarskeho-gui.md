# Plán implementácie: vývojárske GUI mapovania

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Cieľ:** monitor v Rerune s kartami (pôdorys pokrytia, stav telefónu, grafy), správa `stat`
z appky a súhrn každého prechodu do `.md`, `.json` a `prechody.csv`.

**Architektúra:** Nový čistý modul `tools/mapping/monitor_passes.py` rozpoznáva prechody,
počíta ich súhrn, píše súbory a skladá text stavu; testuje sa bez Rerunu. `frilens_monitor.py`
dostane nové rozloženie, kreslenie pôdorysu, stav, grafy, prepínanie nahrávok podľa logu
a varovania zo `stat`. Vo FriLens pribudne `PhoneStatus` (Android cez JNI) a `MonitorLink`
posiela `stat` raz za sekundu.

**Technológie:** Python 3.12, Rerun 0.46.1 (`Tabs`, `Grid`, `TextDocument` v Markdowne,
`Boxes2D`, `LineStrips2D`), Unity 6000.4.11f1, `AndroidJavaObject` a `AndroidJNI`.

**Spec:** [návrh vývojárskeho GUI](2026-12-13-navrh-vyvojarskeho-gui.md).

Príkaz `PY` = `& "$env:USERPROFILE\frilens-venv\Scripts\python.exe"`. Commity bez traileru
`Co-Authored-By`.

---

## Súbory

| súbor | čo |
|---|---|
| `tools/mapping/view_coverage.py` | `cells()`, `stats()` |
| `tools/mapping/monitor_passes.py` (nový) | `PassTracker`, `write_summary`, `summary_markdown`, `status_markdown` |
| `tools/mapping/frilens_monitor.py` | `Alerts.stat`, `Scene` (karty, pôdorys, stav, grafy, nahrávky), `dispatch`, `receive`, `demo`, selftesty |
| `tools/mapping/protocol.py` | dokumentácia správy `stat` |
| `Assets/_Game/Scripts/Runtime/PhoneStatus.cs` (nový) | batéria, teplota, tepelný stav, voľné miesto |
| `Assets/_Game/Scripts/Runtime/MappingCapture.cs` | `FailedCount`, `QueueLength`, `PassNumber` |
| `Assets/_Game/Scripts/Runtime/MonitorLink.cs` | `stat` raz za sekundu, fps |
| `Assets/_Game/Editor/SceneWiring.cs` | `link.m_Logger`, `link.m_Capture` |
| `tools/mapping/README.md`, `CHANGELOG.md` | dokumentácia |

---

### Task 1: Štatistika pokrytia

**Files:** Modify `tools/mapping/view_coverage.py`, `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kontrola** — v `check_coverage` na koniec:

```python
    c2 = Coverage()
    c2.add_view(0.0, 0.0, 0.0, 1.0)
    cells, n1, n2, n3 = c2.stats()
    check("pokrytie: z jedného pohľadu sú všetky bunky červené", cells > 0 and n1 == cells)
    c2.add_view(0.0, 4.0, 0.0, -1.0)
    cells, n1, n2, n3 = c2.stats()
    check("pokrytie: súčty sedia", n1 + n2 + n3 == cells and n2 > 0
          and len(c2.cells()) == cells)
```

- [ ] **Step 2:** `PY tools\mapping\frilens_monitor.py --selftest` → `CHYBA … 'Coverage' object has no attribute 'stats'`

- [ ] **Step 3:** do triedy `Coverage` za `seen`:

```python
    def cells(self):
        """(ix, iz, sectors seen) for every cell seen at least once."""
        return [(ix, iz, bin(mask).count("1")) for (ix, iz), mask in self.masks.items()]

    def stats(self):
        """(cells seen, from 1 direction, from 2, from 3 or more)."""
        counts = [min(n, 3) for *_, n in self.cells()]
        return len(counts), counts.count(1), counts.count(2), counts.count(3)
```

- [ ] **Step 4:** selftest → `42/42 kontrol prešlo`
- [ ] **Step 5:** `git commit -m "feat(mapping): štatistika pokrytia podľa počtu smerov"`

---

### Task 2: Prechody, súhrny a text stavu

**Files:** Create `tools/mapping/monitor_passes.py`; modify `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kontroly** — import pod `from view_coverage …`:

```python
from monitor_passes import PassTracker, status_markdown, write_summary  # noqa: E402
```

a pod `check_alerts`:

```python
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
```

a `check_passes` pridať do `SELFTESTS` za `check_alerts`.

- [ ] **Step 2:** selftest → `ModuleNotFoundError: No module named 'monitor_passes'`

- [ ] **Step 3: `monitor_passes.py`**

```python
"""Passes of a mapping session as the monitor sees them, and what gets written about each.

A pass starts when FriLens reports map.on and ends when it goes off or its number changes.
All but write_summary is pure: times, poses and stat messages go in, dicts come out, so the
selftest drives it without a phone or Rerun. Times are the phone's seconds since app start.
"""
import csv
import json
import math
import os
import statistics

from view_coverage import Coverage

SUMMARY_COLUMNS = [
    "log", "prechod", "zaciatok", "trvanie_s", "snimky", "zlyhane", "draha_m",
    "bunky", "zelene_pct", "zlte_pct", "cervene_pct", "straty", "naslepo_s", "skoky",
    "rozmazane", "rychle_otacanie", "kabel_s", "bateria_zac", "bateria_kon", "teplota_max",
    "miesto_kon_gb", "fps_median",
]

LABELS = {
    "log": "log", "prechod": "prechod", "zaciatok": "začiatok (s od štartu appky)",
    "trvanie_s": "trvanie (s)", "snimky": "snímky uložené", "zlyhane": "snímky zlyhané",
    "draha_m": "dráha (m)", "bunky": "videné bunky 0,5 m", "zelene_pct": "zelené, 3+ smery (%)",
    "zlte_pct": "žlté, 2 smery (%)", "cervene_pct": "červené, 1 smer (%)",
    "straty": "straty sledovania", "naslepo_s": "naslepo (s)", "skoky": "skoky",
    "rozmazane": "varovania rozmazania", "rychle_otacanie": "varovania rýchleho otáčania",
    "kabel_s": "bez dát z telefónu (s)", "bateria_zac": "batéria na začiatku (%)",
    "bateria_kon": "batéria na konci (%)", "teplota_max": "teplota max (°C)",
    "miesto_kon_gb": "voľné miesto na konci (GB)", "fps_median": "fps (medián)",
}


def pct(part, whole):
    return round(100.0 * part / whole, 1) if whole else 0.0


def mmss(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


class PassTracker:
    """Sums up the passes of one app session (one log)."""

    def __init__(self, log):
        self.log = log
        self.current = None
        self._tracking = True
        self._lost_at = None
        self._last_p = None

    def stat(self, t, s):
        """One stat message. Returns the summary of a pass that just ended, else None."""
        m = s.get("map") or {}
        on, n = bool(m.get("on")), m.get("n")
        done = None
        if self.current is not None:
            same = on and n == self.current["prechod"]
            if same or not on:  # the message that ends a pass still carries its final counts
                self._update(t, s, m)
            if not same:
                done = self._close()
        if on and self.current is None:
            self.current = self._open(t, n, s)
            self._update(t, s, m)
        return done

    def pose(self, t, p, tracking):
        c = self.current
        if c is not None:
            if tracking and self._tracking and self._last_p is not None:
                step = math.dist(p, self._last_p)
                if step < 1.0:  # a relocalisation jump is not walking
                    c["_draha"] += step
            if not tracking and self._tracking:
                c["straty"] += 1
            if tracking and not self._tracking and self._lost_at is not None:
                c["_naslepo"] += t - self._lost_at
        if not tracking and self._tracking:
            self._lost_at = t
        self._tracking = tracking
        self._last_p = p

    def snap(self, x, z, forward_x, forward_z):
        if self.current is not None:
            self.current["_coverage"].add_view(x, z, forward_x, forward_z)

    def alert(self, text):
        if self.current is None:
            return
        for prefix, key in (("skok", "skoky"), ("rozmazané", "rozmazane"),
                            ("rýchle otáčanie", "rychle_otacanie")):
            if text.startswith(prefix):
                self.current[key] += 1

    def cable(self, seconds):
        if self.current is not None:
            self.current["_kabel"] += seconds

    def finish(self):
        """Ends a pass still running (the monitor is closing). Its summary, or None."""
        return self._close() if self.current is not None else None

    def _open(self, t, n, s):
        return {"log": self.log, "prechod": n, "_start": t, "_end": t, "snimky": 0, "zlyhane": 0,
                "_draha": 0.0, "_coverage": Coverage(), "straty": 0, "_naslepo": 0.0, "skoky": 0,
                "rozmazane": 0, "rychle_otacanie": 0, "_kabel": 0.0, "_bat0": s.get("bat"),
                "_bat": s.get("bat"), "_temp": None, "_free": None, "_fps": []}

    def _update(self, t, s, m):
        c = self.current
        c["_end"] = t
        c["snimky"] = m.get("saved", c["snimky"])
        c["zlyhane"] = m.get("failed", c["zlyhane"])
        if s.get("bat") is not None:
            c["_bat"] = s["bat"]
        if s.get("temp") is not None:
            c["_temp"] = s["temp"] if c["_temp"] is None else max(c["_temp"], s["temp"])
        if s.get("free") is not None:
            c["_free"] = s["free"]
        if s.get("fps") is not None:
            c["_fps"].append(s["fps"])

    def _close(self):
        c, self.current = self.current, None
        cells, n1, n2, n3 = c["_coverage"].stats()
        return {
            "log": c["log"], "prechod": c["prechod"], "zaciatok": round(c["_start"], 1),
            "trvanie_s": round(c["_end"] - c["_start"], 1), "snimky": c["snimky"],
            "zlyhane": c["zlyhane"], "draha_m": round(c["_draha"], 2), "bunky": cells,
            "zelene_pct": pct(n3, cells), "zlte_pct": pct(n2, cells), "cervene_pct": pct(n1, cells),
            "straty": c["straty"], "naslepo_s": round(c["_naslepo"], 1), "skoky": c["skoky"],
            "rozmazane": c["rozmazane"], "rychle_otacanie": c["rychle_otacanie"],
            "kabel_s": round(c["_kabel"], 1),
            "bateria_zac": None if c["_bat0"] is None else round(100 * c["_bat0"]),
            "bateria_kon": None if c["_bat"] is None else round(100 * c["_bat"]),
            "teplota_max": None if c["_temp"] is None else round(c["_temp"], 1),
            "miesto_kon_gb": None if c["_free"] is None else round(c["_free"] / 1e9, 2),
            "fps_median": round(statistics.median(c["_fps"]), 1) if c["_fps"] else None,
        }


def summary_markdown(s):
    lines = [f"# Prechod {s['prechod']} z {s['log']}", "", "| | |", "|---|---|"]
    lines += [f"| {LABELS[k]} | {'—' if s.get(k) is None else s[k]} |" for k in SUMMARY_COLUMNS]
    if s.get("kabel_s"):
        lines += ["", f"Monitor nemal z telefónu dáta {s['kabel_s']} s: pokrytie a dráha môžu byť neúplné."]
    return "\n".join(lines) + "\n"


def write_summary(folder, summary):
    """<log>-map<n>-monitor.md and .json, and one row of prechody.csv. Returns the path stem."""
    os.makedirs(folder, exist_ok=True)
    stem = os.path.join(folder, f"{summary['log']}-map{summary['prechod']}-monitor")
    with open(stem + ".json", "w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2)
    with open(stem + ".md", "w", encoding="utf-8") as handle:
        handle.write(summary_markdown(summary))
    table = os.path.join(folder, "prechody.csv")
    new = not os.path.exists(table)
    with open(table, "a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_COLUMNS)
        if new:
            writer.writeheader()
        writer.writerow({k: "" if summary.get(k) is None else summary[k] for k in SUMMARY_COLUMNS})
    return stem


def status_markdown(f):
    """The status panel. f is a dict of whatever is known; missing values are left out."""
    head = (f"## MAPUJE · prechod {f.get('pass_n')} · {mmss(f.get('pass_s', 0))}"
            if f.get("mapping") else "## NEMAPUJE")
    rows = []
    if f.get("saved") is not None:
        rows.append(("snímky", f"{f['saved']} uložených · {f.get('failed') or 0} zlyhaných · "
                               f"{f.get('queue') or 0} čaká"))
    cells, n1, n2, n3 = f.get("coverage", (0, 0, 0, 0))
    if cells:
        rows.append(("pokrytie", f"{pct(n3, cells):.0f} % zelených · {pct(n2, cells):.0f} % žltých · "
                                 f"{pct(n1, cells):.0f} % červených (z {cells} buniek)"))
    rows.append(("dráha", f"{f.get('walked', 0.0):.1f} m"))
    if f.get("lost_now_s") is not None:
        tracking = f"STRATENÉ už {f['lost_now_s']:.0f} s"
    else:
        tracking = f.get("tracking", "?")
        if f.get("lost_ago_s") is not None:
            tracking += f" · posledná strata pred {mmss(f['lost_ago_s'])} ({f['lost_len_s']:.1f} s)"
    rows.append(("sledovanie", tracking))
    rows.append(("kábel", f"ok · výpadky spolu {f['cable_s']:.0f} s" if f.get("cable_s") else "ok"))
    phone = []
    if f.get("bat") is not None:
        phone.append(f"batéria {f['bat'] * 100:.0f} %" + (" (nabíja)" if f.get("chg") else ""))
    if f.get("temp") is not None:
        phone.append(f"{f['temp']:.1f} °C")
    if f.get("therm"):
        phone.append(f"tepelný stav {f['therm']}")
    if f.get("free") is not None:
        phone.append(f"{f['free'] / 1e9:.1f} GB voľných")
    if f.get("fps") is not None:
        phone.append(f"{f['fps']:.0f} fps")
    if phone:
        rows.append(("telefón", " · ".join(phone)))
    motion = f"otáčanie {f.get('ang') or 0:.0f} °/s (snímky do 30)"
    if f.get("sharp") is not None:
        motion += f" · ostrosť {f['sharp']:.0f}"
    rows.append(("pohyb", motion))
    table = "\n".join(f"| {name} | {value} |" for name, value in rows)
    return f"{head}\n\n| | |\n|---|---|\n{table}\n"
```

- [ ] **Step 4:** selftest → `56/56 kontrol prešlo`
- [ ] **Step 5:** `git commit -m "feat(mapping): prechody, súhrny a text stavu pre monitor"`

---

### Task 3: Varovania zo `stat`

**Files:** Modify `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kontrola** — na koniec `check_alerts`:

```python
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
```

- [ ] **Step 2:** selftest → `CHYBA  check_alerts spadol: AttributeError(… 'stat')`

- [ ] **Step 3:** v `Alerts.__init__` na koniec:

```python
        self._stat_flags = {}
        self._failed = None
```

a metóda za `silence`:

```python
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
```

- [ ] **Step 4:** selftest → `62/62 kontrol prešlo`
- [ ] **Step 5:** `git commit -m "feat(mapping): varovania zo stavu telefónu"`

---

### Task 4: Nové rozloženie, pôdorys, stav, grafy a nahrávky

**Files:** Modify `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kontrola** — pod `check_live`:

```python
def check_session(check):
    directory = tempfile.mkdtemp(prefix="frilens-monitor-")
    scene = Scene(rrd_path=os.path.join(directory, "first.rrd"), viewer=False, summary_dir=directory)
    scene.stat(0.0, {"log": "frilens-a", "map": {"on": True, "n": 1, "saved": 1}})
    scene.pose(0.5, (0.0, 1.4, 0.0), (0.0, 0.0, 0.0, 1.0), "Tracking", 5.0)
    scene.snap(0.5, (0.0, 1.4, 0.0), (0.0, 0.0, 0.0, 1.0))
    scene.stat(1.0, {"log": "frilens-b", "map": {"on": False, "n": 0}})
    scene.close()
    names = set(os.listdir(directory))
    check("nahrávky: jedna na každý log", {"monitor-frilens-a.rrd", "monitor-frilens-b.rrd"} <= names)
    check("nahrávky: prechod sa uzavrie pri novom logu", "frilens-a-map1-monitor.md" in names)
```

a do `SELFTESTS` na koniec `check_session`.

- [ ] **Step 2:** selftest → `CHYBA  check_session spadol: TypeError(… 'summary_dir')`

- [ ] **Step 3: Nové rozloženie** — `BLUEPRINT` nahradiť:

```python
BLUEPRINT = rrb.Blueprint(
    rrb.Tabs(
        rrb.Horizontal(
            rrb.Spatial3DView(origin="world", name="3D"),
            rrb.Spatial2DView(origin="plan", name="pôdorys"),
            rrb.Vertical(
                rrb.TextDocumentView(origin="status", name="stav"),
                rrb.Spatial2DView(origin="camera", name="kamera"),
                rrb.TextLogView(origin="alerts", name="varovania"),
                row_shares=[3, 2, 2],
            ),
            column_shares=[3, 4, 3],
            name="Skenovanie",
        ),
        rrb.Grid(
            rrb.TimeSeriesView(origin="phone/bateria", name="batéria (%)"),
            rrb.TimeSeriesView(origin="phone/teplota", name="teplota (°C)"),
            rrb.TimeSeriesView(origin="phone/miesto", name="voľné miesto (GB)"),
            rrb.TimeSeriesView(origin="phone/fps", name="fps"),
            rrb.TimeSeriesView(origin="phone/otacanie", name="otáčanie (°/s)"),
            rrb.TimeSeriesView(origin="phone/ostrost", name="ostrosť náhľadu"),
            name="Telefón",
        ),
    ),
)
```

a pod `LOGS` pridať:

```python
CONE_M = 1.5
HALF_FOV = math.radians(21.0)  # the same as Coverage: the phone upright, the sensor's short side


def plan_xy(p):
    """A point of ARCore space on the floor plan: +Z of ARCore is up on the screen."""
    return (p[0], -p[2])


def unique_path(path):
    """path, or path with -2, -3 … when a file of that name exists (a monitor restarted mid-session)."""
    stem, ext = os.path.splitext(path)
    k = 2
    while os.path.exists(path):
        path = f"{stem}-{k}{ext}"
        k += 1
    return path
```

- [ ] **Step 4: `Chunked` aj pre pôdorys** — triedu nahradiť:

```python
class Chunked:
    """A growing list of points sent in entities of `size`; only the last one is re-sent."""

    def __init__(self, path, strip, size=100, plane=False):
        self.path, self.strip, self.size, self.plane = path, strip, size, plane
        self.points = []

    def add(self, p, color):
        self.points.append(p)
        k = (len(self.points) - 1) // self.size
        start = k * self.size
        if self.strip:
            chunk = self.points[max(0, start - 1):]  # overlap one point so the line is unbroken
            kind = rr.LineStrips2D if self.plane else rr.LineStrips3D
            rr.log(f"{self.path}/{k}", kind([chunk], colors=[color]))
        else:
            kind = rr.Points2D if self.plane else rr.Points3D
            rr.log(f"{self.path}/{k}", kind(self.points[start:], colors=[color],
                                            radii=0.05 if self.plane else 0.03))
```

- [ ] **Step 5: `Scene`** — celú triedu nahradiť:

```python
class Scene:
    """Everything that goes to Rerun. One recording per app session (the log name in stat)."""

    def __init__(self, rrd_path=None, viewer=True, summary_dir=LOGS):
        self.viewer = viewer
        self.summary_dir = summary_dir
        self.rrd_dir = os.path.dirname(os.path.abspath(rrd_path)) if rrd_path else LOGS
        self.alerts = []
        self.summaries = []
        self.log = None
        if viewer:
            # The venv is usually not activated, so rerun.exe is not on PATH; it sits next to python.
            viewer_exe = shutil.which("rerun", path=os.path.dirname(sys.executable))
            rr.spawn(port=VIEWER_PORT, connect=False, executable_path=viewer_exe)
        self._start(rrd_path)

    def _start(self, rrd_path, recording_id=None):
        rr.init("frilens_monitor", recording_id=recording_id)
        sinks = [rr.GrpcSink(f"rerun+http://127.0.0.1:{VIEWER_PORT}/proxy")] if self.viewer else []
        if rrd_path:
            sinks.append(rr.FileSink(str(rrd_path)))
        rr.set_sinks(*sinks, default_blueprint=BLUEPRINT)
        rr.log("world", rr.ViewCoordinates.LEFT_HAND_Y_UP, static=True)  # the same axes as Unity
        rr.log("world/phone/camera", rr.Pinhole(fov_y=1.0, aspect_ratio=0.75,
                                                camera_xyz=rr.ViewCoordinates.RUF,
                                                image_plane_distance=0.3), static=True)
        self.trajectory = Chunked("world/trajectory", strip=True)
        self.snaps = Chunked("world/snaps", strip=False)
        self.plan_trajectory = Chunked("plan/trajectory", strip=True, plane=True)
        self.plan_snaps = Chunked("plan/snaps", strip=False, plane=True)
        self.coverage = Coverage()
        self.passes = PassTracker(self.log)
        self.snap_count = 0
        self.walked = 0.0
        self.stat_last = {}
        self.tracking = "?"
        self.lost = None          # (start, end) of the last loss of tracking
        self.cable_s = 0.0
        self.ang = 0.0
        self.sharp = None
        self.t = 0.0
        self._lost_since = None
        self._last_p = None
        self._coverage_at = -1e9
        self._status_at = -1e9

    def session(self, log):
        """A new app session: close its passes, then a new recording and .rrd named after the log."""
        self._finish()
        rr.disconnect()
        self.log = log
        self._start(unique_path(os.path.join(self.rrd_dir, f"monitor-{log}.rrd")), recording_id=log)

    def pose(self, t, p, q, tracking, ang=None):
        rr.set_time(TIMELINE, duration=t)
        self.t = t
        ok = tracking == "Tracking"
        self.trajectory.add(p, BLUE if ok else RED)
        self.plan_trajectory.add(plan_xy(p), BLUE if ok else RED)
        if ok and self._last_p is not None:
            step = math.dist(p, self._last_p)
            if step < 1.0:  # a relocalisation jump is not walking
                self.walked += step
        self._last_p = p
        if not ok and self._lost_since is None:
            self._lost_since = t
        if ok and self._lost_since is not None:
            self.lost = (self._lost_since, t)
            self._lost_since = None
        self.tracking = tracking
        self.passes.pose(t, p, ok)
        rr.log("world/phone", rr.Transform3D(translation=p, quaternion=rr.Quaternion(xyzw=q)))
        if ang is not None:
            self.ang = ang
            rr.log("phone/otacanie/rychlost", rr.Scalars(ang))
            rr.log("phone/otacanie/hranica", rr.Scalars(30.0))
        rr.log("plan/phone", rr.Points2D([plan_xy(p)], radii=0.08, colors=[WHITE]))
        f = forward(q)
        if math.hypot(f[0], f[2]) >= 0.3:
            heading = math.atan2(f[0], -f[2])  # on the plan: x right, y = -z
            ends = [(p[0] + CONE_M * math.sin(heading + a), -p[2] - CONE_M * math.cos(heading + a))
                    for a in (-HALF_FOV, HALF_FOV)]
            rr.log("plan/cone", rr.LineStrips2D([[ends[0], plan_xy(p), ends[1]]], colors=[WHITE]))
        else:
            rr.log("plan/cone", rr.Clear(recursive=False))
        if t - self._coverage_at >= 1.0:
            self._coverage_at = t
            self.draw_coverage()
        if t - self._status_at >= 1.0:
            self._status_at = t
            rr.log("status", rr.TextDocument(status_markdown(self.status_fields()),
                                             media_type=rr.MediaType.MARKDOWN))

    def draw_coverage(self):
        cells = self.coverage.cells()
        if not cells:
            return
        c = self.coverage.cell
        rr.log("plan/coverage", rr.Boxes2D(
            centers=[((ix + 0.5) * c, -(iz + 0.5) * c) for ix, iz, _ in cells],
            half_sizes=[(0.48 * c, 0.48 * c)] * len(cells),
            colors=[COLORS[min(n, 3)] + (150,) for *_, n in cells]))
        xs = [ix for ix, _, _ in cells]
        zs = [iz for _, iz, _ in cells]
        x0, x1 = math.floor(min(xs) * c) - 1, math.ceil((max(xs) + 1) * c) + 1
        y0, y1 = -math.ceil((max(zs) + 1) * c) - 1, -math.floor(min(zs) * c) + 1
        lines = ([[(x, y0), (x, y1)] for x in range(x0, x1 + 1)]
                 + [[(x0, y), (x1, y)] for y in range(y0, y1 + 1)])
        rr.log("plan/grid", rr.LineStrips2D(lines, colors=[(90, 90, 90)], radii=0.005, draw_order=5))

    def status_fields(self):
        s = self.stat_last
        m = s.get("map") or {}
        current = self.passes.current
        f = {"mapping": bool(m.get("on")), "pass_n": m.get("n"),
             "pass_s": (self.t - current["_start"]) if current else 0,
             "saved": m.get("saved"), "failed": m.get("failed"), "queue": m.get("queue"),
             "coverage": self.coverage.stats(),
             "walked": current["_draha"] if current else self.walked,
             "tracking": self.tracking, "cable_s": self.cable_s, "ang": self.ang, "sharp": self.sharp,
             "bat": s.get("bat"), "chg": s.get("chg"), "temp": s.get("temp"), "therm": s.get("therm"),
             "free": s.get("free"), "fps": s.get("fps")}
        if self._lost_since is not None:
            f["lost_now_s"] = self.t - self._lost_since
        elif self.lost is not None:
            f["lost_ago_s"], f["lost_len_s"] = self.t - self.lost[1], self.lost[1] - self.lost[0]
        return f

    def snap(self, t, p, q):
        rr.set_time(TIMELINE, duration=t)
        self.snaps.add(p, WHITE)
        self.plan_snaps.add(plan_xy(p), WHITE)
        f = forward(q)
        if math.hypot(f[0], f[2]) >= 0.3:  # straight at the floor or ceiling: no heading to speak of
            self.coverage.add_view(p[0], p[2], f[0], f[2])
            self.passes.snap(p[0], p[2], f[0], f[2])
        self.snap_count += 1

    def stat(self, t, s):
        if s.get("log") and s["log"] != self.log:
            self.session(s["log"])
        rr.set_time(TIMELINE, duration=t)
        self.stat_last = s
        for key, path, scale in (("bat", "phone/bateria", 100.0), ("temp", "phone/teplota", 1.0),
                                 ("free", "phone/miesto", 1e-9), ("fps", "phone/fps", 1.0)):
            if s.get(key) is not None:
                rr.log(path, rr.Scalars(s[key] * scale))
        done = self.passes.stat(t, s)
        if done:
            self._write(done)

    def preview(self, t, jpeg):
        """Shows the preview and returns its sharpness (variance of the Laplacian)."""
        rr.set_time(TIMELINE, duration=t)
        rr.log("camera/preview", rr.EncodedImage(contents=jpeg, media_type="image/jpeg"))
        gray = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
        self.sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var()) if gray is not None else 0.0
        rr.log("phone/ostrost", rr.Scalars(self.sharp))
        return self.sharp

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
        self.passes.alert(text)
        print(f"{t:8.1f} s  {level:<5}  {text}", flush=True)

    def cable_gap(self, seconds):
        self.cable_s += seconds
        self.passes.cable(seconds)

    def _write(self, summary):
        stem = write_summary(self.summary_dir, summary)
        self.summaries.append(summary)
        self.alert(self.t, "INFO", f"prechod {summary['prechod']} uložený: {summary['snimky']} snímok, "
                                   f"{summary['zelene_pct']:.0f} % zelených, súhrn {os.path.basename(stem)}.md")

    def _finish(self):
        done = self.passes.finish()
        if done:
            self._write(done)

    def close(self):
        self._finish()
        rr.disconnect()
```

a `from view_coverage import COLORS, Coverage` ostáva.

- [ ] **Step 6: `dispatch` a `receive`** — v `dispatch` vetvu `pose` nahradiť a pridať `stat`:

```python
    if kind == "pose":
        p, q = tuple(header["p"]), tuple(header["q"])
        tracking = header.get("tr", "?")
        ang = float(header.get("ang", 0.0))
        scene.pose(t, p, q, tracking, ang)
        found = alerts.pose(t, p, tracking, header.get("why", ""), ang)
    elif kind == "stat":
        scene.stat(t, header)
        found = alerts.stat(t, header)
```

v `receive` za `if not data: break`:

```python
        gap = time.monotonic() - heard
        if gap >= alerts.silence_s:
            scene.cable_gap(gap)
```

- [ ] **Step 7:** selftest → `64/64 kontrol prešlo`
- [ ] **Step 8:** `git commit -m "feat(mapping): monitor s kartami, pôdorysom, stavom telefónu a nahrávkou na reláciu"`

---

### Task 5: `demo` so stavom a dvoma prechodmi

**Files:** Modify `tools/mapping/frilens_monitor.py`

- [ ] **Step 1: Kontrola** — v `check_live` `Scene(…)` nahradiť
`Scene(rrd_path=os.path.join(directory, "live.rrd"), viewer=False, summary_dir=directory)` a na
koniec pridať:

```python
    check("živé: 3 správy stat", counts.get("stat") == 3)
    check("živé: súhrn prechodu", os.path.exists(os.path.join(directory, "frilens-demo-map1-monitor.md"))
          and os.path.exists(os.path.join(directory, "prechody.csv")))
```

To isté `summary_dir=directory` aj v `check_replay`.

- [ ] **Step 2:** selftest → `CHYBA  živé: 3 správy stat`

- [ ] **Step 3:** v `demo` pred `with socket…`:

```python
    on = lambda t: 0.5 <= t < 18.0 or t >= 20.0  # two passes with a pause
    number = lambda t: 1 if t < 19.0 else 2
    saved = {1: 0, 2: 0}
```

snímku posielať len pri mapovaní (podmienku na `snap` rozšíriť o `on(t) and`), za `sock.sendall(encode({"t": "snap", …}))` pridať `saved[number(t)] += 1`, a na koniec tela cyklu pred `if realtime:`:

```python
            if tick % 10 == 0:
                sock.sendall(encode({
                    "t": "stat", "time": t, "log": "frilens-demo", "bat": round(max(0.1, 0.2 - 0.003 * t), 3),
                    "chg": False, "temp": round(31.0 + 0.05 * t, 1), "therm": 0, "free": 4.2e9, "fps": 30.0,
                    "map": {"on": on(t), "n": number(t), "saved": saved[number(t)], "failed": 0, "queue": 0}}))
```

- [ ] **Step 4:** selftest → `66/66 kontrol prešlo`
- [ ] **Step 5: Naživo** — karta 1: `PY tools\mapping\frilens_monitor.py live --rrd <scratchpad>\gui.rrd`,
karta 2: `PY tools\mapping\frilens_monitor.py demo`. Čaká sa: dva prechody, varovanie batérie okolo
17 s, dva súhrny v `Documents\Robin\unity\frilens\logs`, nahrávka `monitor-frilens-demo.rrd`.
Súhrny z dema potom z logov zmazať (`frilens-demo-*`, riadky dema v `prechody.csv`).
- [ ] **Step 6:** `git commit -m "feat(mapping): demo posiela stav telefónu a dva prechody"`

---

### Task 6: Appka posiela `stat`

**Files:** Create `Assets/_Game/Scripts/Runtime/PhoneStatus.cs`; modify `MappingCapture.cs`,
`MonitorLink.cs`, `Assets/_Game/Editor/SceneWiring.cs`, `tools/mapping/protocol.py`

- [ ] **Step 1: `PhoneStatus.cs`**

```csharp
using System;
using UnityEngine;

namespace FriLens
{
    /// <summary>
    /// Battery, its temperature, the thermal state and free storage, read from Android for the
    /// monitor once a second. A value the platform cannot tell (the editor, Android before 10)
    /// stays null and is left out of the message.
    ///
    /// The Android calls are compiled everywhere and guarded at run time, so the editor compiles
    /// the same code the phone runs.
    /// </summary>
    public static class PhoneStatus
    {
        public struct Reading
        {
            public float? Battery;
            public bool? Charging;
            public float? TemperatureC;
            public int? Thermal;
            public long? FreeBytes;
        }

        static AndroidJavaObject s_Activity;

        public static Reading Read()
        {
            var r = new Reading();
            if (SystemInfo.batteryLevel >= 0f)
                r.Battery = SystemInfo.batteryLevel;
            if (SystemInfo.batteryStatus != BatteryStatus.Unknown)
                r.Charging = SystemInfo.batteryStatus is BatteryStatus.Charging or BatteryStatus.Full;
            if (Application.platform != RuntimePlatform.Android)
                return r;

            try { r.FreeBytes = FreeBytes(); } catch (Exception) { }
            try { r.Thermal = Thermal(); } catch (Exception) { }
            try { r.TemperatureC = BatteryTemperature(); } catch (Exception) { }
            return r;
        }

        static AndroidJavaObject Activity()
        {
            if (s_Activity == null)
            {
                using var player = new AndroidJavaClass("com.unity3d.player.UnityPlayer");
                s_Activity = player.GetStatic<AndroidJavaObject>("currentActivity");
            }
            return s_Activity;
        }

        static long FreeBytes()
        {
            using var stat = new AndroidJavaObject("android.os.StatFs", Application.persistentDataPath);
            return stat.Call<long>("getAvailableBytes");
        }

        static int? Thermal()
        {
            using var version = new AndroidJavaClass("android.os.Build$VERSION");
            if (version.GetStatic<int>("SDK_INT") < 29)
                return null;
            using var power = Activity().Call<AndroidJavaObject>("getSystemService", "power");
            return power.Call<int>("getCurrentThermalStatus");
        }

        // registerReceiver(null, filter) hands back the sticky ACTION_BATTERY_CHANGED intent.
        // AndroidJavaObject cannot pass a typed null, so this one call goes through raw JNI.
        static float? BatteryTemperature()
        {
            using var filter = new AndroidJavaObject("android.content.IntentFilter",
                "android.intent.action.BATTERY_CHANGED");
            var activity = Activity();
            var register = AndroidJNIHelper.GetMethodID(activity.GetRawClass(), "registerReceiver",
                "(Landroid/content/BroadcastReceiver;Landroid/content/IntentFilter;)Landroid/content/Intent;", false);
            var intent = AndroidJNI.CallObjectMethod(activity.GetRawObject(), register,
                new[] { new jvalue { l = IntPtr.Zero }, new jvalue { l = filter.GetRawObject() } });
            if (AndroidJNI.ExceptionOccurred() != IntPtr.Zero)
            {
                AndroidJNI.ExceptionClear();
                return null;
            }
            if (intent == IntPtr.Zero)
                return null;

            var intentClass = AndroidJNI.GetObjectClass(intent);
            var name = AndroidJNI.NewStringUTF("temperature");
            try
            {
                var getInt = AndroidJNIHelper.GetMethodID(intentClass, "getIntExtra", "(Ljava/lang/String;I)I", false);
                var tenths = AndroidJNI.CallIntMethod(intent, getInt,
                    new[] { new jvalue { l = name }, new jvalue { i = int.MinValue } });
                return tenths == int.MinValue ? null : tenths / 10f;
            }
            finally
            {
                AndroidJNI.DeleteLocalRef(name);
                AndroidJNI.DeleteLocalRef(intentClass);
                AndroidJNI.DeleteLocalRef(intent);
            }
        }
    }
}
```

- [ ] **Step 2: `MappingCapture`** — za `public string FolderPath => m_Folder;`:

```csharp
        /// <summary>Snapshots of this pass that were dropped or failed to save.</summary>
        public int FailedCount => Volatile.Read(ref m_Failed);

        /// <summary>Snapshots converted and waiting to be written.</summary>
        public int QueueLength => m_Jobs?.Count ?? 0;

        /// <summary>The pass running or last run, 0 before the first.</summary>
        public int PassNumber => m_PassCount;
```

- [ ] **Step 3: `MonitorLink`** — polia pod `m_PointClouds`:

```csharp
        [SerializeField] SessionLogger m_Logger;
        [SerializeField] MappingCapture m_Capture;
```

polia stavu pod `float[] m_PointBuffer;`:

```csharp
        float m_NextStat;
        int m_FrameCount;
        float m_FrameWindowStart;
        float m_Fps;
```

na začiatok `Update` (pred `if (!m_Connected …`):

```csharp
            m_FrameCount++;
            if (Time.unscaledTime - m_FrameWindowStart >= 1f)
            {
                m_Fps = m_FrameCount / (Time.unscaledTime - m_FrameWindowStart);
                m_FrameCount = 0;
                m_FrameWindowStart = Time.unscaledTime;
            }
```

v `Update` za blok `m_NextPoints`:

```csharp
            if (now >= m_NextStat)
            {
                m_NextStat = now + 1f;
                SendStat(now);
            }
```

a metódu za `SendSnap`:

```csharp
        void SendStat(float now)
        {
            var s = PhoneStatus.Read();
            var b = new StringBuilder(TimeField(now));
            if (m_Logger != null && m_Logger.FilePath.Length > 0)
                b.Append(",\"log\":\"").Append(System.IO.Path.GetFileNameWithoutExtension(m_Logger.FilePath)).Append('"');
            if (s.Battery.HasValue)
                b.Append(",\"bat\":").Append(s.Battery.Value.ToString("F3", CultureInfo.InvariantCulture));
            if (s.Charging.HasValue)
                b.Append(",\"chg\":").Append(s.Charging.Value ? "true" : "false");
            if (s.TemperatureC.HasValue)
                b.Append(",\"temp\":").Append(s.TemperatureC.Value.ToString("F1", CultureInfo.InvariantCulture));
            if (s.Thermal.HasValue)
                b.Append(",\"therm\":").Append(s.Thermal.Value.ToString(CultureInfo.InvariantCulture));
            if (s.FreeBytes.HasValue)
                b.Append(",\"free\":").Append(s.FreeBytes.Value.ToString(CultureInfo.InvariantCulture));
            b.Append(",\"fps\":").Append(m_Fps.ToString("F1", CultureInfo.InvariantCulture));
            if (m_Capture != null)
                b.Append(",\"map\":{\"on\":").Append(m_Capture.IsCapturing ? "true" : "false")
                    .Append(",\"n\":").Append(m_Capture.PassNumber)
                    .Append(",\"saved\":").Append(m_Capture.SavedCount)
                    .Append(",\"failed\":").Append(m_Capture.FailedCount)
                    .Append(",\"queue\":").Append(m_Capture.QueueLength).Append('}');
            Post("stat", b.ToString());
        }
```

- [ ] **Step 4: `SceneWiring`** — za `Set(link, "m_PointClouds", pointClouds);`:

```csharp
            Set(link, "m_Logger", logger);
```

a za `Set(hud, "m_Capture", capture);`:

```csharp
            Set(link, "m_Capture", capture);
```

do riadku `wired: …` doplniť `link(logger, capture)`.

- [ ] **Step 5: `protocol.py`** — do docstringu za riadok `points`:

```
  {"t":"stat","time":12.3,"log":"frilens-…","bat":0.64,"chg":true,"temp":33.5,"therm":0,
   "free":5210000000,"fps":29.8,"map":{"on":true,"n":2,"saved":184,"failed":0,"queue":1}}
                                            once a second; fields the phone cannot tell are left out
```

- [ ] **Step 6: Kompilácia** — Unity MCP `Assets/Refresh`, konzola bez chýb.
- [ ] **Step 7: Zapojenie** — Unity MCP `FriLens/Wire Scene` (uloží scénu), v diffe scény
`m_Logger` a `m_Capture` na `MonitorLink`.
- [ ] **Step 8: Skúška v editore** — monitor `live`, Play mode 15 s: monitor hlási „telefón
pripojený“, stav ukazuje `NEMAPUJE` a fps; v `.rrd` sú `phone/fps` a `status`.
- [ ] **Step 9:** commit C# a scény: `feat(mapping): appka posiela stav telefónu do monitora`

---

### Task 7: Dokumentácia a board

- [ ] `tools/mapping/README.md`: v časti Monitor opísať karty, stav, súhrny a `prechody.csv`,
nové varovania.
- [ ] `CHANGELOG.md`, `0.4.1-alpha` → `### Added`: stav telefónu (batéria, teplota, miesto, fps,
snímky) do monitora raz za sekundu.
- [ ] Board: karta „Vývojárske GUI mapovania“ do Hotové, karta „Vyhodnotenie mapy a lokalizácie
v Rerune“ do Backlogu.
- [ ] `git commit -m "docs(mapping): vývojárske GUI, súhrny prechodov"`

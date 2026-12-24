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
    if f.get("place"):
        rows.append(("poloha", f["place"]))
    if f.get("gopro"):
        rows.append(("GoPro", f["gopro"]))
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

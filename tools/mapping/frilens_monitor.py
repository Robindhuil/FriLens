#!/usr/bin/env python3
"""Live monitor of a FriLens mapping pass, drawn in Rerun.

    python tools/mapping/frilens_monitor.py live
    python tools/mapping/frilens_monitor.py replay C:/.../frilens-20261003-134724.csv
    python tools/mapping/frilens_monitor.py demo
    python tools/mapping/frilens_monitor.py --selftest

live listens on 127.0.0.1:47800, keeps `adb reverse` set up so the phone reaches it over
the cable, and draws what FriLens sends (protocol.py). replay draws an old session log.
demo pretends to be a phone, to try live without one.
"""
from __future__ import annotations

import argparse
import glob
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

import cv2
import numpy as np
import rerun as rr
import rerun.blueprint as rrb

sys.path.insert(1, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # after tools/mapping
from frilens_eval import jump_events, read_log  # noqa: E402  (tools/frilens_eval.py)
from protocol import PORT, Reader, encode  # noqa: E402


# --- selftest ----------------------------------------------------------------------


def check_protocol(check):
    first = encode({"t": "img", "time": 1.5}, b"\x00\x01\n\x02")
    second = encode({"t": "pose", "time": 2.0})
    reader = Reader()
    got = []
    for byte in first + second:  # TCP may cut anywhere, so feed one byte at a time
        got += reader.feed(bytes([byte]))
    check("protokol: dve správy po bajtoch", len(got) == 2)
    check("protokol: dĺžka dát v hlavičke", got[0][0].get("n") == 4)
    check("protokol: dáta s \\n prežijú", got[0][1] == b"\x00\x01\n\x02")
    check("protokol: správa bez dát", got[1] == ({"t": "pose", "time": 2.0}, b""))
    try:
        Reader().feed(b'{"t":"img","n":-5}\n')
        check("protokol: záporná dĺžka odmietnutá", False)
    except ValueError:
        check("protokol: záporná dĺžka odmietnutá", True)


SELFTESTS = (check_protocol,)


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

    parser = argparse.ArgumentParser(description="Živý monitor mapovania FriLens v Rerune.")
    parser.add_argument("--selftest", action="store_true", help="overí logiku bez telefónu a okna")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())

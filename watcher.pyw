"""
Watches for FL Key 49 USB connection and manages midivolume.py lifecycle.
Runs silently at Windows login via Task Scheduler.
"""

import subprocess
import sys
import os
import time

import mido

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MIDIVOLUME = os.path.join(SCRIPT_DIR, "midivolume.py")
PYTHONW = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")

POLL_INTERVAL = 2   # seconds


def fl_key_present():
    try:
        return any("FL" in p or "key" in p.lower() for p in mido.get_input_names())
    except Exception:
        return False


def start_midivolume():
    return subprocess.Popen(
        [PYTHONW, MIDIVOLUME],
        creationflags=subprocess.CREATE_NO_WINDOW,
        cwd=SCRIPT_DIR,
    )


def main():
    proc = None

    while True:
        present = fl_key_present()
        running = proc is not None and proc.poll() is None

        if present and not running:
            proc = start_midivolume()
        elif not present and running:
            proc.terminate()
            proc = None

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()

"""
Watches for FL Key 49 USB connection and manages midi_automator.py lifecycle.
Runs silently at Windows login via Task Scheduler.

Yields to SC MIDI Map when it is active (flag file present).
"""

import subprocess
import sys
import os
import time

import mido

SCRIPT_DIR    = os.path.dirname(os.path.abspath(__file__))
MAIN_SCRIPT   = os.path.join(SCRIPT_DIR, "midi_automator.py")
PYTHONW       = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
POLL_INTERVAL = 2

# Written by SC MIDI Map when it connects; deleted when it disconnects
SC_MIDIMAP_FLAG = r"C:\projects\sc_midimap_active.flag"


def fl_key_present():
    try:
        return any(
            "fl" in p.lower() or "novation" in p.lower()
            for p in mido.get_input_names()
        )
    except Exception:
        return False


def sc_midimap_active():
    return os.path.exists(SC_MIDIMAP_FLAG)


def start_main():
    return subprocess.Popen(
        [PYTHONW, MAIN_SCRIPT],
        creationflags=subprocess.CREATE_NO_WINDOW,
        cwd=SCRIPT_DIR,
    )


def stop_proc(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


def main():
    proc = None

    while True:
        present   = fl_key_present()
        sc_active = sc_midimap_active()
        running   = proc is not None and proc.poll() is None

        if sc_active:
            if running:
                stop_proc(proc)
                proc = None
        elif present:
            if not running:
                proc = start_main()
        else:
            if running:
                stop_proc(proc)
                proc = None

        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()

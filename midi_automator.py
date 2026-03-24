"""
FL Key 49 → Windows 11 Automation Hub

Maps any MIDI control to Windows actions:
  Drum pads / keys    → launch apps, run commands, hotkeys, media controls
  Mod wheel  (CC 1)   → system volume
  Pitch wheel         → real-time pitch shift (requires VB-Cable)
  Knobs               → any action per CC number

All mappings live in config.json — no code edits needed.

Run with --debug to print raw MIDI messages (helps discover pad note numbers).

Requires:
  pip install mido python-rtmidi pycaw comtypes sounddevice numpy
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser

import mido
import numpy as np
import sounddevice as sd
from pycaw.pycaw import AudioUtilities

# ── Paths / flags ─────────────────────────────────────────────────────────────

SCRIPT_DIR  = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "config.json")
DEBUG       = "--debug" in sys.argv


# ── Default config (written on first run if bindings are absent) ──────────────

_DEFAULT_NOTE_MAP: dict[str, int] = {
    # FL Key 49 typical drum pad notes — run with --debug to verify / adjust
    "pad_1": 40, "pad_2": 41, "pad_3": 42, "pad_4": 43,
    "pad_5": 36, "pad_6": 37, "pad_7": 38, "pad_8": 39,
}

_DEFAULT_BINDINGS: dict = {
    "note_on": {
        # ── Top row of pads (left → right) ───────────────────────────────────
        "pad_1": {"action": "launch_admin", "program": "wsl.exe",
                  "label": "WSL (Admin)"},
        "pad_2": {"action": "launch_admin", "program": "powershell.exe",
                  "label": "PowerShell (Admin)"},
        "pad_3": {"action": "launch",       "program": "wt.exe",
                  "label": "Windows Terminal"},
        "pad_4": {"action": "hotkey",       "keys": ["win", "e"],
                  "label": "File Explorer"},
        # ── Bottom row of pads ────────────────────────────────────────────────
        "pad_5": {"action": "media", "key": "play_pause",  "label": "Play / Pause"},
        "pad_6": {"action": "media", "key": "next_track",  "label": "Next Track"},
        "pad_7": {"action": "media", "key": "prev_track",  "label": "Prev Track"},
        "pad_8": {"action": "media", "key": "mute",        "label": "Mute"},
    },
    "control_change": {
        "1": {"action": "volume", "label": "System Volume"},
    },
    "pitchwheel": {
        "default": {"action": "pitch"},
    },
}


# ── Config ────────────────────────────────────────────────────────────────────

class Config:
    def __init__(self):
        self.preferred_output: str         = ""
        self.midi_device: str              = "auto"
        self.note_map: dict[str, int]      = dict(_DEFAULT_NOTE_MAP)
        self.bindings: dict                = _DEFAULT_BINDINGS
        # resolved: {event_type: {int_key_or_"default": binding_dict}}
        self.resolved: dict[str, dict]     = {}
        self._load()

    # ── persistence ───────────────────────────────────────────────────────────

    def _load(self):
        try:
            with open(CONFIG_FILE) as f:
                data = json.load(f)
        except FileNotFoundError:
            data = {}
        except json.JSONDecodeError as exc:
            print(f"[Config] Warning: config.json is malformed ({exc}). Using defaults.")
            data = {}

        self.preferred_output = data.get("preferred_output", self.preferred_output)
        self.midi_device      = data.get("midi_device",      self.midi_device)
        if "note_map" in data:
            self.note_map.update(data["note_map"])
        if "bindings" in data:
            self.bindings = data["bindings"]

        self._resolve()
        self._save()       # ensure file has full structure

    def _resolve(self):
        """Expand friendly names / string keys to integers."""
        self.resolved = {}
        for event_type, entries in self.bindings.items():
            self.resolved[event_type] = {}
            for key, binding in entries.items():
                if key == "default":
                    self.resolved[event_type]["default"] = binding
                    continue
                num: int | None = self.note_map.get(key)
                if num is None:
                    try:
                        num = int(key)
                    except ValueError:
                        print(f"[Config] Warning: cannot resolve key {key!r} — skipping.")
                        continue
                self.resolved[event_type][num] = binding

    def _save(self):
        data = {
            "preferred_output": self.preferred_output,
            "midi_device":      self.midi_device,
            "note_map":         self.note_map,
            "bindings":         self.bindings,
        }
        with open(CONFIG_FILE, "w") as f:
            json.dump(data, f, indent=2)

    def update_preferred_output(self, name: str):
        self.preferred_output = name
        self._save()


# ── Virtual key table (hotkeys via ctypes — no extra deps) ────────────────────

_VK: dict[str, int] = {
    "ctrl": 0x11, "control": 0x11, "lctrl": 0xA2, "rctrl": 0xA3,
    "shift": 0x10, "lshift": 0xA0, "rshift": 0xA1,
    "alt":  0x12, "lalt":  0xA4, "ralt":  0xA5,
    "win":  0x5B, "lwin":  0x5B, "rwin":  0x5C,
    "enter": 0x0D, "return": 0x0D,
    "space": 0x20, "tab":   0x09,
    "esc":  0x1B, "escape": 0x1B,
    "backspace": 0x08,
    "delete": 0x2E, "del":  0x2E,
    "insert": 0x2D, "ins":  0x2D,
    "home":  0x24, "end":   0x23,
    "pgup":  0x21, "pageup":   0x21,
    "pgdn":  0x22, "pagedown": 0x22,
    "up":    0x26, "down":  0x28, "left": 0x25, "right": 0x27,
    "f1":  0x70, "f2":  0x71, "f3":  0x72,  "f4":  0x73,
    "f5":  0x74, "f6":  0x75, "f7":  0x76,  "f8":  0x77,
    "f9":  0x78, "f10": 0x79, "f11": 0x7A,  "f12": 0x7B,
    "printscreen": 0x2C, "prtsc": 0x2C,
    "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91,
    "apps": 0x5D,
}

_MEDIA_VK: dict[str, int] = {
    "play_pause":  0xB3,
    "next_track":  0xB0,
    "prev_track":  0xB1,
    "stop":        0xB2,
    "volume_up":   0xAF,
    "volume_down": 0xAE,
    "mute":        0xAD,
}

_KEYEVENTF_KEYUP = 0x0002


def _get_vk(key: str) -> int | None:
    k = key.lower()
    if k in _VK:
        return _VK[k]
    if len(k) == 1:
        r = ctypes.windll.user32.VkKeyScanW(ord(k))
        if r == -1:
            return None
        return r & 0xFF
    return None


def _send_keys(vks: list[int]):
    for vk in vks:
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.04)
    for vk in reversed(vks):
        ctypes.windll.user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)


# ── Action dispatcher ─────────────────────────────────────────────────────────

def _shell_exec(program: str, args: str = "", admin: bool = False):
    verb = "runas" if admin else "open"
    ctypes.windll.shell32.ShellExecuteW(None, verb, program, args or None, None, 1)


def dispatch(binding: dict, midi_value: int = 0) -> str | None:
    """Execute the action described by binding. Returns an error string or None."""
    action = binding.get("action", "")
    try:
        if action == "launch":
            _shell_exec(binding["program"], binding.get("args", ""), admin=False)

        elif action == "launch_admin":
            _shell_exec(binding["program"], binding.get("args", ""), admin=True)

        elif action == "run":
            cmd   = binding["command"]
            shell = binding.get("shell", False)
            admin = binding.get("admin", False)
            if admin:
                _shell_exec("cmd.exe", f'/c "{cmd}"', admin=True)
            else:
                subprocess.Popen(
                    cmd,
                    shell=shell,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    cwd=binding.get("cwd") or None,
                )

        elif action == "hotkey":
            keys = binding.get("keys", [])
            vks  = [_get_vk(k) for k in keys]
            vks  = [v for v in vks if v is not None]
            if not vks:
                return f"No valid VK codes for: {keys}"
            _send_keys(vks)

        elif action == "media":
            key = binding.get("key", "play_pause")
            vk  = _MEDIA_VK.get(key)
            if vk is None:
                return f"Unknown media key: {key!r}"
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)

        elif action == "open_url":
            webbrowser.open(binding["url"])

        elif action in ("volume", "pitch"):
            pass  # handled directly in midi_thread

        else:
            return f"Unknown action: {action!r}"

    except KeyError as exc:
        return f"Missing config field: {exc}"
    except Exception as exc:
        return str(exc)

    return None


# ── Shared audio state ────────────────────────────────────────────────────────

_semitones      = 0.0
_semitones_lock = threading.Lock()

PITCH_WHEEL_MAX = 8192
SEMITONE_RANGE  = 2.0
PITCH_DEADZONE  = 200


# ── Real-time pitch shifter (overlap-add, unchanged from midivolume.py) ───────

class RealtimePitchShift:
    WIN = 2048
    HOP = 512

    def __init__(self, channels: int):
        self.channels = channels
        self.window   = np.hanning(self.WIN).astype(np.float32)
        self._norm    = self.window.sum() / self.HOP
        self.in_buf   = np.zeros((channels, self.WIN),            dtype=np.float32)
        self.out_buf  = np.zeros((channels, self.WIN + self.HOP), dtype=np.float32)

    def process(self, audio: np.ndarray, semitones: float) -> np.ndarray:
        self.in_buf[:, :-self.HOP] = self.in_buf[:, self.HOP:]
        self.in_buf[:, -self.HOP:] = audio
        windowed = self.in_buf * self.window
        if abs(semitones) < 0.01:
            grain = windowed
        else:
            ratio  = 2.0 ** (semitones / 12.0)
            new_n  = max(2, int(round(self.WIN / ratio)))
            old_x  = np.linspace(0.0, 1.0, self.WIN)
            new_x  = np.linspace(0.0, 1.0, new_n)
            resampled = np.array(
                [np.interp(new_x, old_x, windowed[c]) for c in range(self.channels)],
                dtype=np.float32,
            )
            grain = np.zeros((self.channels, self.WIN), dtype=np.float32)
            n = min(new_n, self.WIN)
            grain[:, :n] = resampled[:, :n]
            grain *= self.window
        self.out_buf[:, :self.WIN] += grain / max(self._norm, 1e-6)
        out = self.out_buf[:, :self.HOP].copy()
        self.out_buf[:, :self.WIN]  = self.out_buf[:, self.HOP:]
        self.out_buf[:, self.WIN:]  = 0.0
        return out


# ── Volume ────────────────────────────────────────────────────────────────────

_vol_interface = None

def set_volume(value_0_to_127: int):
    global _vol_interface
    if _vol_interface is None:
        _vol_interface = AudioUtilities.GetSpeakers().EndpointVolume
    try:
        _vol_interface.SetMasterVolumeLevelScalar(value_0_to_127 / 127.0, None)
    except Exception:
        _vol_interface = None
        raise


# ── Audio device helpers ──────────────────────────────────────────────────────

def _is_virtual(name: str) -> bool:
    n = name.upper()
    return "CABLE" in n or "VOICEMEETER" in n


def _find_cable_input() -> int | None:
    for i, d in enumerate(sd.query_devices()):
        name = d["name"].upper()
        if d["max_input_channels"] > 0 and (
            "CABLE OUTPUT" in name
            or ("CABLE" in name and "VB-AUDIO" in name)
            or "VOICEMEETER" in name
        ):
            return i
    return None


def _find_real_output(preferred: str) -> int:
    devices = sd.query_devices()
    if preferred:
        for i, d in enumerate(devices):
            if d["max_output_channels"] > 0 and preferred in d["name"]:
                return i
    for i, d in enumerate(devices):
        if d["max_output_channels"] > 0 and not _is_virtual(d["name"]):
            return i
    return sd.default.device[1]


# ── Pitch stream (background thread) ─────────────────────────────────────────

def _run_pitch_stream(cable_idx: int, preferred_out: str, osd):
    out_idx     = _find_real_output(preferred_out)
    in_info     = sd.query_devices(cable_idx)
    out_info    = sd.query_devices(out_idx)
    sample_rate = int(in_info["default_samplerate"])
    channels    = min(in_info["max_input_channels"], 2)

    default_out = sd.default.device[1]
    if default_out >= 0 and not _is_virtual(sd.query_devices(default_out)["name"]):
        osd.notify("Pitch shift: no audio path",
                   "Set Windows default output to 'CABLE Input'",
                   duration_ms=10000)

    shifter = RealtimePitchShift(channels)

    def callback(indata, outdata, frames, time_info, status):
        with _semitones_lock:
            st = _semitones
        outdata[:] = shifter.process(indata.T.astype(np.float32), st).T

    osd.notify("Pitch shift active",
               f"{in_info['name']}  \u2192  {out_info['name']}",
               duration_ms=4000)
    with sd.Stream(
        device=(cable_idx, out_idx),
        samplerate=sample_rate,
        blocksize=RealtimePitchShift.HOP,
        dtype="float32",
        channels=channels,
        callback=callback,
    ):
        while True:
            time.sleep(1)


def start_pitch_thread(preferred_out: str, osd):
    def watcher():
        notified = False
        while True:
            idx = _find_cable_input()
            if idx is not None:
                notified = False
                try:
                    _run_pitch_stream(idx, preferred_out, osd)
                except Exception as exc:
                    osd.notify("Pitch stream error", str(exc)[:70], duration_ms=6000)
                time.sleep(2)
            else:
                if not notified:
                    osd.notify("Pitch shift needs VB-Cable",
                               "vb-audio.com/Cable  \u2192  set output to 'CABLE Input'",
                               duration_ms=10000)
                    notified = True
                time.sleep(5)
    threading.Thread(target=watcher, daemon=True).start()


# ── OSD overlay ───────────────────────────────────────────────────────────────

class OSD:
    W  = 360
    H  = 90
    BG = "#1a1a1a"
    FG = "#ffffff"
    FG2 = "#999999"

    _C = {
        "volume": "#00aaff",
        "pitch":  "#ff9900",
        "action": "#22cc66",
        "error":  "#ff4444",
        "info":   "#666666",
    }

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.90)
        self.root.configure(bg=self.BG)
        self.root.resizable(False, False)

        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        self.root.geometry(f"{self.W}x{self.H}+{(sw - self.W) // 2}+{sh - self.H - 60}")

        self._lbl = tk.Label(self.root, text="", font=("Segoe UI", 13, "bold"),
                             fg=self.FG,  bg=self.BG)
        self._lbl.pack(pady=(10, 2))

        self._sub = tk.Label(self.root, text="", font=("Segoe UI", 9),
                             fg=self.FG2, bg=self.BG)
        self._sub.pack()

        self._cv = tk.Canvas(self.root, width=self.W - 40, height=8,
                             bg="#2a2a2a", bd=0, highlightthickness=0)
        self._cv.pack(padx=20, pady=(4, 0))
        self._bar = self._cv.create_rectangle(0, 0, 0, 8,
                                              fill=self._C["volume"], width=0)

        self._hide_job = None
        self._pending  = None
        self.root.withdraw()
        self._poll()

    def _poll(self):
        if self._pending is not None:
            self._apply(*self._pending)
            self._pending = None
        self.root.after(30, self._poll)

    def _apply(self, title, sub, ratio, color, ms):
        self._lbl.config(text=title)
        self._sub.config(text=sub)
        w = int((self.W - 40) * max(0.0, min(1.0, ratio)))
        self._cv.coords(self._bar, 0, 0, w, 8)
        self._cv.itemconfig(self._bar, fill=color)
        if self._hide_job:
            self.root.after_cancel(self._hide_job)
        self.root.deiconify()
        self._hide_job = self.root.after(ms, self.root.withdraw)

    # ── public (called from MIDI thread) ─────────────────────────────────────

    def update_volume(self, pct: int):
        self._pending = (f"Volume  {pct}%", "", pct / 100,
                         self._C["volume"], 1500)

    def update_pitch(self, semitones: float):
        if abs(semitones) < 0.05:
            return
        sign  = "+" if semitones >= 0 else ""
        ratio = 0.5 + semitones / (SEMITONE_RANGE * 2)
        self._pending = (f"Pitch  {sign}{semitones:.2f} st", "", ratio,
                         self._C["pitch"], 800)

    def notify(self, title: str, body: str = "", duration_ms: int = 3000):
        self._pending = (title, body, 0.0, self._C["info"], duration_ms)

    def show_action(self, label: str, error: str | None = None):
        if error:
            self._pending = (f"\u2717  {label}", error[:55], 0.0,
                             self._C["error"], 3500)
        else:
            self._pending = (f"\u2713  {label}", "", 1.0,
                             self._C["action"], 1800)

    def run(self):
        self.root.mainloop()


# ── MIDI port finding ─────────────────────────────────────────────────────────

def find_midi_port(hint: str) -> str:
    ports = mido.get_input_names()
    if not ports:
        sys.exit("No MIDI input ports found. Is the FL Key 49 plugged in?")
    if hint.lower() == "auto":
        for p in ports:
            if "fl" in p.lower() or "novation" in p.lower():
                return p
        return ports[0]
    for p in ports:
        if hint.lower() in p.lower():
            return p
    return ports[0]


# ── MIDI thread ───────────────────────────────────────────────────────────────

def midi_thread(cfg: Config, osd: OSD):
    global _semitones

    port_name = find_midi_port(cfg.midi_device)
    print(f"[MIDI] Opened: {port_name}")
    if DEBUG:
        print("[DEBUG] All incoming MIDI messages will be printed.")
        print("[DEBUG] Press pads/turn knobs to discover their note/CC numbers.\n")

    try:
        with mido.open_input(port_name) as port:
            for msg in port:
                if DEBUG:
                    print(f"  {msg}")

                # ── Note on ───────────────────────────────────────────────────
                if msg.type == "note_on" and msg.velocity > 0:
                    binding = cfg.resolved.get("note_on", {}).get(msg.note)
                    if binding and binding.get("action") not in ("volume", "pitch"):
                        label = binding.get("label", binding.get("action"))
                        err   = dispatch(binding, msg.velocity)
                        osd.show_action(label, err)

                # ── Note off (velocity=0 note_on counts too) ──────────────────
                # Bindings with "trigger": "release" in note_on section fire here
                elif msg.type in ("note_off",) or (
                    msg.type == "note_on" and msg.velocity == 0
                ):
                    binding = cfg.resolved.get("note_on", {}).get(msg.note)
                    if binding and binding.get("trigger") == "release":
                        label = binding.get("label", binding.get("action"))
                        err   = dispatch(binding, 0)
                        osd.show_action(label, err)

                # ── Control change ────────────────────────────────────────────
                elif msg.type == "control_change":
                    binding = cfg.resolved.get("control_change", {}).get(msg.control)
                    if not binding:
                        continue
                    action  = binding.get("action")
                    label   = binding.get("label", action)
                    trigger = binding.get("trigger", "any")

                    if action == "volume":
                        try:
                            set_volume(msg.value)
                        except Exception:
                            pass
                        osd.update_volume(round(msg.value / 127 * 100))
                    else:
                        fired = (
                            trigger == "any"
                            or (trigger == "press"   and msg.value >= 64)
                            or (trigger == "release" and msg.value < 64)
                        )
                        if fired:
                            err = dispatch(binding, msg.value)
                            osd.show_action(label, err)

                # ── Pitch wheel ───────────────────────────────────────────────
                elif msg.type == "pitchwheel":
                    binding = cfg.resolved.get("pitchwheel", {}).get("default")
                    if binding and binding.get("action") == "pitch":
                        pw = msg.pitch
                        if abs(pw) < PITCH_DEADZONE:
                            pw = 0
                        st = (pw / PITCH_WHEEL_MAX) * SEMITONE_RANGE
                        with _semitones_lock:
                            _semitones = st
                        osd.update_pitch(st)

    except Exception as exc:
        print(f"[MIDI] Error: {exc}")
    finally:
        with _semitones_lock:
            _semitones = 0.0
        osd.root.after(0, osd.root.quit)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    cfg = Config()

    # Persist real speaker name before user may switch default to VB-Cable
    try:
        idx = sd.default.device[1]
        if idx >= 0:
            name = sd.query_devices(idx)["name"]
            if not _is_virtual(name) and name != cfg.preferred_output:
                cfg.update_preferred_output(name)
    except Exception:
        pass

    osd = OSD()
    start_pitch_thread(cfg.preferred_output, osd)

    t = threading.Thread(target=midi_thread, args=(cfg, osd), daemon=True)
    t.start()

    try:
        osd.run()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

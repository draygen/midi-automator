"""
Modulation wheel → Windows system volume + on-screen display
FL Key 49 (or any MIDI controller) via USB

Requires: pip install mido python-rtmidi pycaw comtypes
"""

import mido
from pycaw.pycaw import AudioUtilities
import sys
import threading
import tkinter as tk


# ── Volume ────────────────────────────────────────────────────────────────────

def get_volume_interface():
    return AudioUtilities.GetSpeakers().EndpointVolume


def set_volume(volume_interface, value_0_to_127):
    scalar = value_0_to_127 / 127.0
    volume_interface.SetMasterVolumeLevelScalar(scalar, None)


# ── OSD overlay ───────────────────────────────────────────────────────────────

class VolumeOSD:
    HIDE_AFTER_MS = 1500
    WIDTH = 320
    HEIGHT = 80
    BAR_COLOR = "#00aaff"
    BG_COLOR = "#1a1a1a"
    TEXT_COLOR = "#ffffff"

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("")
        self.root.overrideredirect(True)          # no title bar
        self.root.attributes("-topmost", True)    # always on top
        self.root.attributes("-alpha", 0.88)
        self.root.configure(bg=self.BG_COLOR)
        self.root.resizable(False, False)

        # Position: bottom-centre of primary screen
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = (sw - self.WIDTH) // 2
        y = sh - self.HEIGHT - 60
        self.root.geometry(f"{self.WIDTH}x{self.HEIGHT}+{x}+{y}")

        # Label
        self.label = tk.Label(
            self.root, text="Volume", font=("Segoe UI", 13, "bold"),
            fg=self.TEXT_COLOR, bg=self.BG_COLOR
        )
        self.label.pack(pady=(10, 4))

        # Bar canvas
        self.canvas = tk.Canvas(
            self.root, width=self.WIDTH - 40, height=16,
            bg="#333333", bd=0, highlightthickness=0
        )
        self.canvas.pack(padx=20)
        self.bar = self.canvas.create_rectangle(0, 0, 0, 16, fill=self.BAR_COLOR, width=0)

        self._hide_job = None
        self.root.withdraw()   # start hidden
        self._pending_pct = None
        self._poll()

    def _poll(self):
        """Check for updates from the MIDI thread every 30 ms."""
        if self._pending_pct is not None:
            self._apply(self._pending_pct)
            self._pending_pct = None
        self.root.after(30, self._poll)

    def _apply(self, pct):
        self.label.config(text=f"Volume  {pct}%")
        bar_w = int((self.WIDTH - 40) * pct / 100)
        self.canvas.coords(self.bar, 0, 0, bar_w, 16)

        if self._hide_job:
            self.root.after_cancel(self._hide_job)
        self.root.deiconify()
        self._hide_job = self.root.after(self.HIDE_AFTER_MS, self.root.withdraw)

    def update(self, pct):
        """Called from the MIDI thread — just set a flag, poll loop handles it."""
        self._pending_pct = pct

    def run(self):
        self.root.mainloop()


# ── MIDI ──────────────────────────────────────────────────────────────────────

def find_fl_key_port():
    ports = mido.get_input_names()
    print("Available MIDI input ports:")
    for i, p in enumerate(ports):
        print(f"  [{i}] {p}")

    for p in ports:
        if "FL" in p or "key" in p.lower():
            print(f"\nAuto-selected: {p}")
            return p

    if not ports:
        print("\nNo MIDI input ports found. Is the FL Key 49 plugged in?")
        sys.exit(1)

    idx = int(input(f"\nEnter port number [0-{len(ports)-1}]: "))
    return ports[idx]


def midi_thread(vol, osd):
    port_name = find_fl_key_port()

    try:
        with mido.open_input(port_name) as port:
            for msg in port:
                if msg.type == "control_change" and msg.control == 1:
                    set_volume(vol, msg.value)
                    pct = round(msg.value / 127 * 100)
                    osd.update(pct)
    except Exception:
        pass
    finally:
        # Device disconnected — shut down the OSD window so the process exits
        osd.root.after(0, osd.root.quit)


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    vol = get_volume_interface()
    osd = VolumeOSD()

    t = threading.Thread(target=midi_thread, args=(vol, osd), daemon=True)
    t.start()

    try:
        osd.run()   # tkinter mainloop blocks here (main thread)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()

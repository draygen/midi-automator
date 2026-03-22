@echo off
echo Installing dependencies...
pip install mido python-rtmidi pycaw comtypes

echo.
echo Starting MIDI volume controller...
python midivolume.py
pause

"""Press each pad once — records the note number for each."""
import mido

ports = mido.get_input_names()
print(f"Listening on: {ports[0]}")
print("Press each pad once, top-left to bottom-right...\n")

notes = []
with mido.open_input(ports[0]) as p:
    for msg in p:
        if msg.type == "note_on" and msg.velocity > 0:
            pad_num = len(notes) + 1
            notes.append(msg.note)
            print(f"  pad_{pad_num} = note {msg.note}  (channel {msg.channel + 1})")
            if len(notes) >= 8:
                break

print("\n--- note_map for config.json ---")
for i, note in enumerate(notes, 1):
    print(f'  "pad_{i}": {note}')

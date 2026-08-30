#!/usr/bin/env python3
"""Generate a BetterTouchTool preset that wires a push-to-talk key to `dictate`.

    ./make-preset.py            # default: F14, no modifiers
    ./make-preset.py F13 fn     # any key from KEYCODES + optional modifiers
    ./make-preset.py --list

Produces dictation.bttpreset next to this script. Import it with
BTT -> Preset menu -> Import. If BTT's preset schema has drifted, wiring the
two triggers by hand in the UI takes about two minutes -- see README.md.
"""

import json
import os
import sys
import uuid

# Keys worth using for push-to-talk: they have no default job of their own.
KEYCODES = {
    "F13": 105, "F14": 107, "F15": 113, "F16": 106, "F17": 64,
    "F18": 79, "F19": 80, "F20": 90,
    "RIGHT_OPTION": 61, "RIGHT_COMMAND": 54, "RIGHT_CONTROL": 62,
    "CAPS_LOCK": 57,
}

MODIFIERS = {
    "shift": 131072, "control": 262144, "ctrl": 262144,
    "option": 524288, "alt": 524288, "command": 1048576, "cmd": 1048576,
    "fn": 8388608,
}

HERE = os.path.dirname(os.path.abspath(__file__))
DICTATE = os.path.join(HERE, "dictate")
NAMESPACE = uuid.UUID("6f1d2e14-0f0e-4f0e-9f0e-d1c7a7100000")


def trigger(keycode, modifiers, on_down, script, order):
    label = "Dictation: start recording" if on_down else "Dictation: transcribe and insert"
    return {
        "BTTTriggerType": 0,
        "BTTTriggerTypeDescription": "Keyboard Shortcut",
        "BTTTriggerClass": "BTTTriggerTypeKeyboardShortcut",
        "BTTPredefinedActionType": 206,
        "BTTPredefinedActionName": "Execute Shell Script / Task",
        "BTTShellTaskActionScript": script,
        "BTTShellTaskActionConfig": "/bin/bash:::-c:::-:::",
        "BTTShortcutKeyCode": keycode,
        "BTTShortcutModifierKeys": modifiers,
        "BTTTriggerOnDown": 1 if on_down else 0,
        "BTTAdditionalConfiguration": str(modifiers),
        "BTTEnabled": 1,
        "BTTEnabled2": 1,
        "BTTOrder": order,
        "BTTUUID": str(uuid.uuid5(NAMESPACE, f"{keycode}-{modifiers}-{on_down}")).upper(),
        "BTTUseCustomTriggerLabel": 1,
        "BTTTriggerLabel": label,
    }


def main(argv):
    if "--list" in argv:
        print("keys:      " + ", ".join(KEYCODES))
        print("modifiers: " + ", ".join(sorted(set(MODIFIERS))))
        return 0

    key = (argv[0] if argv else "F14").upper()
    if key not in KEYCODES:
        print(f"unknown key {key!r}; try --list", file=sys.stderr)
        return 2
    mods = 0
    for m in argv[1:]:
        if m.lower() not in MODIFIERS:
            print(f"unknown modifier {m!r}; try --list", file=sys.stderr)
            return 2
        mods |= MODIFIERS[m.lower()]

    preset = {
        "BTTPresetName": "Whisper Dictation",
        "BTTPresetContent": [{
            "BTTAppBundleIdentifier": "BTTGeneral",
            "BTTAppName": "All Apps",
            "BTTTriggers": [
                trigger(KEYCODES[key], mods, True, f"'{DICTATE}' start", 0),
                trigger(KEYCODES[key], mods, False, f"'{DICTATE}' stop", 1),
            ],
        }],
    }

    out = os.path.join(HERE, "dictation.bttpreset")
    with open(out, "w") as fh:
        json.dump(preset, fh, indent=2)
    mod_names = [n for n, v in MODIFIERS.items() if v & mods and n in ("shift", "control", "option", "command", "fn")]
    print(f"wrote {out}")
    print(f"  key: {'+'.join(mod_names + [key])} (keycode {KEYCODES[key]}, modifiers {mods})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

# Push-to-talk dictation (MLX Whisper + BetterTouchTool)

![A pompous hamster in uniform stands on one big key and speaks into a microphone](https://raw.githubusercontent.com/trieloff/the-little-dictatee/main/docs/hero.webp)

Hold a key, speak, release. The audio is transcribed locally by
`whisper-large-v3-turbo` running on the GPU via MLX, then inserted into
whatever text field has focus, followed by Return.

Nothing leaves the machine.

Requires an Apple-silicon Mac, [BetterTouchTool](https://folivora.ai),
and `brew install sox ffmpeg cliclick`.

## Quickstart

    git clone https://github.com/trieloff/the-little-dictatee.git
    cd the-little-dictatee
    ./install.sh                 # venv + model + launch agent
    ./dictate test               # end-to-end check, no microphone needed

`install.sh` downloads the model on first run (~1.5 GB). Then wire the key in
BetterTouchTool (below), and optionally symlink the CLI:

    ln -s "$PWD/dictate" ~/.local/bin/dictate

On a warm daemon a short utterance round-trips in about **0.6s**.

### Trying it without BetterTouchTool

`start` and `stop` are ordinary commands, and the recording persists between
them:

    dictate start          # begin recording
    dictate stop --print   # transcribe and print, without typing anywhere

Use `--print` in a terminal. Plain `dictate stop` pastes into the focused app
and presses Return -- which, if that app is your shell, runs what you said.

## Wiring BetterTouchTool

Two triggers on the same key -- one on press, one on release.

**Option A -- import the preset.** In BTT: `Preset` menu -> `Import`, choose
`dictation.bttpreset`. It binds **F14**. To use a different key, regenerate
first: `./make-preset.py F13`, or `./make-preset.py --list` to see the
options.

The preset is written against BTT's undocumented export schema, so if the
import comes in wrong, use option B -- it is genuinely faster than debugging
JSON.

**Option B -- by hand (about two minutes).** In BTT, with trigger type
`Keyboard Shortcuts` and `All Apps` selected, add two shortcuts on the same
key:

| Shortcut | Advanced settings | Action | Script |
|---|---|---|---|
| your key | **Trigger on key down: ON** | Execute Shell Script / Task | `~/.local/share/dictation/dictate start` |
| same key | **Trigger on key down: OFF** (fires on release) | Execute Shell Script / Task | `~/.local/share/dictation/dictate stop` |

Set the shell to `/bin/bash` with `-c` for both -- BTT's default.

**Pick a key with no other job.** F13-F20, right Option, or right Command.
If you bind a key that already types something, a short tap will still emit
that key's normal character, because the down-trigger cannot swallow it
retroactively. Check your existing BTT bindings before choosing: F13 in
particular is often already taken, which is why the default here is F14.

## Permissions

On the first real dictation macOS will ask for **Microphone** access. The
prompt names *BetterTouchTool*, not `sox` -- macOS attributes recording to
the responsible parent process. Allow it. BTT also needs **Accessibility**,
which it already has if your existing triggers work.

## How the 500ms hold works

The down-trigger fires immediately at 0ms; there is no way to ask BTT to wait.
So `dictate` records from the moment of the press, and on release compares
elapsed time against `MIN_HOLD_MS`. A tap shorter than that throws the
recording away and does nothing. This is more reliable than a BTT-side delay
and it means the first half-second of speech is never clipped.

## Configuration

`~/.config/dictation/config.env`:

| Setting | Default | |
|---|---|---|
| `MIN_HOLD_MS` | 500 | taps shorter than this are ignored |
| `SEND_RETURN` | 1 | set 0 to insert text without pressing Return |
| `DELIVERY` | `paste` | `paste` (⌘V, fast and lossless) or `type` (real keystrokes via cliclick, slower, ASCII-safe only) |
| `MAX_SECONDS` | 120 | hard cap on one recording |
| `SOUNDS` | 1 | Tink on start, Pop on stop |
| `DICTATION_LANGUAGE` | auto | set `"en"` to skip language detection (slightly faster, avoids the occasional wrong-language guess) |
| `DICTATION_PROMPT` | none | biases spelling -- e.g. `"BetterTouchTool, chezmoi, Trieloff, MLX"` |

Changing `DICTATION_MODEL` or the prompt env vars also requires editing
`net.trieloff.dictated.plist` and re-running `install.sh`, since the daemon
gets its environment from launchd.

`paste` mode saves and restores your clipboard, but only the plain-text
flavor -- copying an image, then dictating, then pasting gives you back text.
Set `RESTORE_CLIPBOARD=0` if you would rather it just leave the transcript on
the clipboard.

## Commands

    dictate status   # is the daemon up?
    dictate test     # end-to-end check using synthesized speech, no mic needed
    dictate start    # bound to key down
    dictate stop     # bound to key up

## Daemon

`net.trieloff.dictated`, loaded from `~/Library/LaunchAgents`. Logs to
`dictated.log`. It holds the model resident, which costs **~1.8 GB of RAM**.
On a machine with RAM to spare that is noise; to reclaim it when idle,
add `DICTATION_IDLE_EXIT` (seconds) to the plist's environment and the daemon
will exit after that long without use -- the next dictation then pays a ~4s
reload on the fallback path.

    launchctl kickstart -k gui/$UID/net.trieloff.dictated   # restart
    launchctl bootout gui/$UID/net.trieloff.dictated        # stop
    ./install.sh                                            # reinstall

If the daemon is down, `dictate` still works: it transcribes in-process
(several seconds) and kicks the daemon so the next one is fast.

## Files

- `dictated.py` -- daemon, holds the model, unix socket
- `transcribe_client.py` -- talks to the daemon, falls back to in-process
- `dictate` -- the script BTT calls; recording, hold gate, insertion
- `make-preset.py` -- generates `dictation.bttpreset` for a chosen key
- `install.sh` -- writes the config, loads the launch agent
- `venv/` -- Python 3.12 with mlx-whisper

## Learning your proper nouns (instead of a keylogger)

`DICTATION_PROMPT` biases Whisper toward the words *you* use -- project
codenames, colleagues' names, tools. Rather than log your keystrokes, the
harvester reads text you have already written and extracts the words that
are not in the system dictionary and that you write capitalized. Those are
your proper nouns.

    dictate learn                          # scan ~/Desktop/kb, update the prompt
    dictate learn ~/notes ~/src/project    # add more sources
    dictate learn ~/Desktop/kb/_raw        # opt in to the big Slack/mail export
    ./harvest_nouns.py                      # dry run: print the list, change nothing

It takes effect on the very next dictation -- no restart, because the prompt
now travels with each transcription request rather than living in the
daemon's startup environment.

**Why not a keylogger.** A system-wide key logger would need Input Monitoring,
would capture your passwords, 2FA codes and private messages into a file on
disk, and is exactly the behaviour macOS malware scanners look for -- a
standing liability for a cosmetic spelling gain. And Whisper's prompt only
holds ~220 tokens, so you never needed everything you type, just a curated
vocabulary. Mining text you have already written gets the same list without
recording anything new. Re-run `dictate learn` whenever your vocabulary
drifts (a cron job or a bb automation can do it weekly).

### Tuning the harvest

- `--top N` -- how many nouns to keep (default 80; trimmed to fit ~800 chars)
- `--min-count N` -- ignore nouns seen fewer than N times (default 2; raise it
  on a big corpus to keep only well-attested names)

The filters, in order: drop dictionary words (with light de-inflection so
`using`/`called` are recognised), drop link paths and bare filenames, drop
month names and common German function words, and finally require a token to
appear capitalized in a majority of uses -- unless it is compound jargon like
`aem.live` or `large-v3-turbo`. Everything surviving that is a name.

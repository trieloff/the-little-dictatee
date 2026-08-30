#!/usr/bin/env python3
"""Ask the daemon to transcribe a wav; fall back to a slow in-process run.

Prints the transcript on stdout. Exits non-zero (with a message on stderr)
if transcription failed. If the daemon is not up, this transcribes directly
-- several seconds slower -- and returns exit code 3 so the caller knows to
kick the daemon for next time.
"""

import json
import os
import socket
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOCKET_PATH = os.path.join(HERE, "dictated.sock")
MODEL = os.environ.get("DICTATION_MODEL", "mlx-community/whisper-large-v3-turbo")


def via_daemon(wav):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(300)
    sock.connect(SOCKET_PATH)
    with sock:
        req = {"wav": wav,
               "language": os.environ.get("DICTATION_LANGUAGE") or None,
               "prompt": os.environ.get("DICTATION_PROMPT") or None}
        sock.sendall((json.dumps(req) + "\n").encode("utf-8"))
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf += chunk
    resp = json.loads(buf.decode("utf-8"))
    if "error" in resp:
        raise RuntimeError(resp["error"])
    return resp["text"]


def direct(wav):
    import mlx_whisper

    kwargs = {"path_or_hf_repo": MODEL}
    if os.environ.get("DICTATION_LANGUAGE"):
        kwargs["language"] = os.environ["DICTATION_LANGUAGE"]
    if os.environ.get("DICTATION_PROMPT"):
        kwargs["initial_prompt"] = os.environ["DICTATION_PROMPT"]
    return (mlx_whisper.transcribe(wav, **kwargs).get("text") or "").strip()


def warm_daemon():
    """Bring the daemon back so the next dictation is fast.

    kickstart only works on an already-bootstrapped service, so fall back to
    bootstrapping the plist if the agent was fully unloaded.
    """
    label = "net.trieloff.dictated"
    domain = f"gui/{os.getuid()}"
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if subprocess.run(["launchctl", "kickstart", f"{domain}/{label}"], **quiet).returncode == 0:
        return
    plist = os.path.expanduser(f"~/Library/LaunchAgents/{label}.plist")
    if os.path.exists(plist):
        subprocess.Popen(["launchctl", "bootstrap", domain, plist], **quiet)


def main():
    if len(sys.argv) != 2:
        print("usage: transcribe_client.py <wav>", file=sys.stderr)
        return 2
    wav = sys.argv[1]
    try:
        sys.stdout.write(via_daemon(wav))
        return 0
    except (FileNotFoundError, ConnectionRefusedError, socket.timeout, OSError):
        pass  # daemon down -- fall through to the slow path
    except RuntimeError as exc:
        print(f"daemon error: {exc}", file=sys.stderr)
        return 1

    print("daemon not running, transcribing in-process", file=sys.stderr)
    try:
        text = direct(wav)
    except Exception as exc:
        print(f"transcription failed: {exc}", file=sys.stderr)
        return 1
    warm_daemon()
    sys.stdout.write(text)
    return 3


if __name__ == "__main__":
    sys.exit(main())

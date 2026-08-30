#!/usr/bin/env python3
"""Persistent MLX Whisper daemon.

Holds the model in memory so each dictation costs only inference time
(~0.2-0.5s for a short utterance on an M-series Mac) instead of the
2-4s the model would otherwise take to load from disk every time.

Protocol: newline-delimited JSON over a unix socket.
  ->  {"wav": "/tmp/dictation.wav"}
  <-  {"text": "hello world"}  |  {"error": "..."}
"""

import json
import os
import socket
import sys
import threading
import time
import wave

SOCKET_PATH = os.path.expanduser("~/.local/share/dictation/dictated.sock")
MODEL = os.environ.get("DICTATION_MODEL", "mlx-community/whisper-large-v3-turbo")
LANGUAGE = os.environ.get("DICTATION_LANGUAGE") or None
INITIAL_PROMPT = os.environ.get("DICTATION_PROMPT") or None
IDLE_EXIT_SECONDS = float(os.environ.get("DICTATION_IDLE_EXIT", "0"))  # 0 = never

_last_use = time.monotonic()


def log(msg):
    print(f"[dictated] {msg}", flush=True)


def warmup():
    """Load and JIT the model against a short silent clip."""
    import mlx_whisper  # noqa: F401  (import cost is part of warmup)

    silence = "/tmp/dictation-warmup.wav"
    with wave.open(silence, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00" * 16000)  # 0.5s of silence
    t0 = time.monotonic()
    mlx_whisper.transcribe(silence, path_or_hf_repo=MODEL)
    log(f"model {MODEL} ready in {time.monotonic() - t0:.1f}s")


def transcribe(wav_path, language=None, prompt=None):
    import mlx_whisper

    kwargs = {"path_or_hf_repo": MODEL}
    lang = language or LANGUAGE
    pr = prompt if prompt is not None else INITIAL_PROMPT
    if lang:
        kwargs["language"] = lang
    if pr:
        kwargs["initial_prompt"] = pr
    result = mlx_whisper.transcribe(wav_path, **kwargs)
    return (result.get("text") or "").strip()


def handle(conn):
    global _last_use
    with conn:
        conn.settimeout(300)
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = conn.recv(4096)
            if not chunk:
                return
            buf += chunk
        try:
            req = json.loads(buf.decode("utf-8"))
            wav = req["wav"]
            if not os.path.exists(wav):
                raise FileNotFoundError(wav)
            t0 = time.monotonic()
            text = transcribe(wav, req.get("language"), req.get("prompt"))
            log(f"transcribed in {time.monotonic() - t0:.2f}s: {text[:60]!r}")
            resp = {"text": text}
        except Exception as exc:  # report back rather than dying
            log(f"error: {exc}")
            resp = {"error": str(exc)}
        _last_use = time.monotonic()
        conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))


def idle_watchdog():
    while True:
        time.sleep(30)
        if IDLE_EXIT_SECONDS and time.monotonic() - _last_use > IDLE_EXIT_SECONDS:
            log("idle timeout, exiting")
            os._exit(0)


def main():
    os.makedirs(os.path.dirname(SOCKET_PATH), exist_ok=True)
    if os.path.exists(SOCKET_PATH):
        os.unlink(SOCKET_PATH)

    warmup()

    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(SOCKET_PATH)
    os.chmod(SOCKET_PATH, 0o600)
    server.listen(4)
    log(f"listening on {SOCKET_PATH}")

    if IDLE_EXIT_SECONDS:
        threading.Thread(target=idle_watchdog, daemon=True).start()

    try:
        while True:
            conn, _ = server.accept()
            handle(conn)
    except KeyboardInterrupt:
        pass
    finally:
        server.close()
        if os.path.exists(SOCKET_PATH):
            os.unlink(SOCKET_PATH)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Agora OS Local AI Tray Assistant (PyQt6, zero QtWebEngine, Unix socket only)."""

import html
import http.client
import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QProcess, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QCursor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

sys.path.insert(0, "/opt/agora/assistant")
import agora_docs_rag  # noqa: E402
import agora_web_search  # noqa: E402

SOCK_PATH = "/run/agora-llm/llm.sock"
SINGLE_SOCK_DIR = Path.home() / ".cache" / "agora-assistant"
SINGLE_SOCK_PATH = SINGLE_SOCK_DIR / "tray.sock"
CONFIG_PATH = Path("/var/lib/agora/llm/config.json")
WHISPER_DIR = Path("/var/lib/agora/llm/whisper")
VOICES_DIR = Path("/var/lib/agora/llm/voices")
KOKORO_DIR = Path("/var/lib/agora/llm/kokoro")
KOKORO_MODEL = KOKORO_DIR / "kokoro-v1.0.onnx"
KOKORO_VOICES_BIN = KOKORO_DIR / "voices-v1.0.bin"
KOKORO_PY = "/opt/agora/llm/kokoro-venv/bin/python"
KOKORO_WORKER = "/opt/agora/assistant/kokoro_worker.py"
WHISPER_BIN = "/opt/agora/llm/bin/whisper-cli"
PIPER_PY = "/opt/agora/llm/piper-venv/bin/python"
CTL_BIN = "/usr/local/sbin/agora-llm-ctl"

DARK_QSS = """
QWidget { background: #121212; color: #e6e6e6; font-family: "DejaVu Sans", sans-serif; font-size: 12px; }
QTabWidget::pane { border: 1px solid #2a2a2e; background: #121212; }
QTabBar::tab { background: #0d0d0f; color: #a0a0a8; padding: 6px 14px; border: 1px solid #2a2a2e; border-bottom: none; }
QTabBar::tab:selected { background: #181818; color: #7ee787; border-top: 2px solid #35a854; }
QPushButton { background: #1e1e22; color: #e6e6e6; border: 1px solid #34343a; border-radius: 3px; padding: 5px 10px; }
QPushButton:hover { border-color: #35a854; }
QPushButton:disabled { color: #666; border-color: #242428; }
QPushButton#primary { background: #1f4d2c; border-color: #35a854; color: #7ee787; font-weight: bold; }
QPushButton#primary:hover { background: #266137; }
QPushButton#danger { background: #4a1c1c; border-color: #8b2c2c; color: #ff7b72; }
QPushButton#copyBtn { background: #18181c; border: 1px solid #34343a; padding: 2px 8px; font-size: 11px; color: #7ee787; }
QLineEdit, QPlainTextEdit, QComboBox { background: #0d0d0f; color: #e6e6e6; border: 1px solid #2e2e34; border-radius: 3px; padding: 5px; }
QComboBox::drop-down { border: none; }
QScrollArea { border: none; background: #121212; }
QFrame#userBubble { background: #1b2a1f; border: 1px solid #2d4e35; border-radius: 4px; }
QFrame#botBubble { background: #181818; border: 1px solid #2a2a2e; border-radius: 4px; }
QFrame#codeCard { background: #0e0e0e; border: 1px solid #2e2e34; border-radius: 4px; }
QFrame#codeHeader { background: #16161a; border-bottom: 1px solid #26262a; }
QFrame#sourcesCard { background: #0e0e0e; border: 1px solid #593524; border-radius: 4px; }
QFrame#sourcesHeader { background: #1e1612; border-bottom: 1px solid #3d2519; }
QCheckBox::indicator { width: 14px; height: 14px; }
QCheckBox#webToggle:checked { color: #e06c3a; font-weight: bold; }
"""

FENCE_RE = re.compile(r"```([^\n`]*)\n(.*?)```", re.DOTALL)


def make_tray_icon(color_hex: str = "#35a854") -> QIcon:
    pix = QPixmap(32, 32)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#0d0d0f"))
    p.setPen(QColor(color_hex))
    p.drawRoundedRect(2, 2, 28, 28, 6, 6)
    p.setBrush(QColor(color_hex))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(9, 9, 14, 14)
    p.end()
    return QIcon(pix)


def load_cfg() -> dict:
    if CONFIG_PATH.is_file():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def pipewire_ready() -> bool:
    pw_cli = shutil.which("pw-cli")
    if not pw_cli:
        return False
    try:
        res = subprocess.run(
            [pw_cli, "info", "0"],
            shell=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        return res.returncode == 0
    except Exception:
        return False


def try_signal_existing_instance(cmd: str) -> bool:
    """Return True if another agora_tray instance accepted our command."""
    if not SINGLE_SOCK_PATH.exists():
        return False
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.0)
            s.connect(str(SINGLE_SOCK_PATH))
            s.sendall((cmd + "\n").encode("utf-8"))
        return True
    except OSError:
        return False


class SingleInstanceServer(QObject):
    command_received = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self._stop = False
        self._srv: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        try:
            SINGLE_SOCK_DIR.mkdir(parents=True, exist_ok=True)
            os.chmod(SINGLE_SOCK_DIR, 0o700)
            if SINGLE_SOCK_PATH.exists():
                SINGLE_SOCK_PATH.unlink(missing_ok=True)
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(str(SINGLE_SOCK_PATH))
            os.chmod(SINGLE_SOCK_PATH, 0o600)
            srv.listen(4)
            srv.settimeout(0.5)
            self._srv = srv
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
            return True
        except OSError:
            return False

    def _loop(self) -> None:
        assert self._srv is not None
        while not self._stop:
            try:
                conn, _ = self._srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(1.0)
                data = conn.recv(64).decode("utf-8", errors="ignore").strip().lower()
                if data in {"toggle", "show", "hide"}:
                    self.command_received.emit(data)
            except OSError:
                pass
            finally:
                conn.close()

    def stop(self) -> None:
        self._stop = True
        if self._srv is not None:
            try:
                self._srv.close()
            except OSError:
                pass
            self._srv = None
        try:
            SINGLE_SOCK_PATH.unlink(missing_ok=True)
        except OSError:
            pass


def split_markdown_segments(text: str) -> list[tuple[str, str, str]]:
    """Split text into ('prose', '', body) or ('code', lang, code). Handles streaming fences."""
    segs: list[tuple[str, str, str]] = []
    pos = 0
    for m in FENCE_RE.finditer(text):
        if m.start() > pos:
            segs.append(("prose", "", text[pos : m.start()]))
        segs.append(("code", (m.group(1) or "text").strip(), m.group(2).rstrip("\n")))
        pos = m.end()
    tail = text[pos:]
    if "```" in tail:
        before, rest = tail.split("```", 1)
        if before:
            segs.append(("prose", "", before))
        if "\n" in rest:
            lang, code = rest.split("\n", 1)
            segs.append(("code", lang.strip() or "text", code))
        else:
            segs.append(("code", rest.strip() or "text", ""))
    elif tail:
        segs.append(("prose", "", tail))
    return segs


def render_prose_html(text: str) -> str:
    escaped = html.escape(text.strip())
    placeholders: list[str] = []

    def stash_code(m: re.Match) -> str:
        idx = len(placeholders)
        placeholders.append(
            f'<code style="background:#0e0e0e;color:#7ee787;padding:1px 3px;'
            f'font-family:monospace;">{m.group(1)}</code>'
        )
        return f"\x00CODE{idx}\x00"

    escaped = re.sub(r"`([^`\n]+)`", stash_code, escaped)
    lines: list[str] = []
    for raw in escaped.splitlines():
        if raw.startswith("### "):
            lines.append(f'<b style="color:#7ee787;">{raw[4:]}</b>')
        elif raw.startswith("## "):
            lines.append(f'<b style="color:#7ee787;font-size:13px;">{raw[3:]}</b>')
        elif raw.startswith("# "):
            lines.append(f'<b style="color:#7ee787;font-size:14px;">{raw[2:]}</b>')
        elif raw.lstrip().startswith(("- ", "* ")):
            lines.append("&nbsp;&bull; " + raw.lstrip()[2:])
        else:
            lines.append(raw)
    joined = "<br>".join(lines)
    joined = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", joined)
    joined = re.sub(r"\*([^*\n]+)\*", r"<i>\1</i>", joined)
    for idx, tag in enumerate(placeholders):
        joined = joined.replace(f"\x00CODE{idx}\x00", tag)
    return joined


class SentenceStreamSplitter:
    """Incremental sentence splitter for streaming TTS; skips fenced code blocks."""

    ABBREVS = {
        "mr", "mrs", "ms", "dr", "prof", "st", "vs", "etc",
        "no", "fig", "approx", "min", "max", "incl", "dept",
    }
    SENT_END_RE = re.compile(r"([.!?]+)(\s+)")

    def __init__(self, min_chars: int = 18, max_chars: int = 240):
        self.min_chars = min_chars
        self.max_chars = max_chars
        self.buf = ""
        self.in_code = False

    def feed(self, chunk: str) -> list[str]:
        if not chunk:
            return []
        self.buf += chunk
        out: list[str] = []

        while self.buf:
            if self.in_code:
                idx = self.buf.find("```")
                if idx == -1:
                    tail_bt = len(self.buf) - len(self.buf.rstrip("`"))
                    self.buf = self.buf[-min(tail_bt, 2) :] if tail_bt else ""
                    break
                self.buf = self.buf[idx + 3 :]
                if self.buf.startswith("\n"):
                    self.buf = self.buf[1:]
                self.in_code = False
                continue

            fence_idx = self.buf.find("```")
            if fence_idx != -1:
                before = self.buf[:fence_idx]
                cleaned = self._clean_prose(before)
                if cleaned:
                    out.append(cleaned)
                out.append("Here's the command in the chat window.")
                self.buf = self.buf[fence_idx + 3 :]
                self.in_code = True
                continue

            hold = 2 if self.buf.endswith("``") else (1 if self.buf.endswith("`") else 0)
            work = self.buf[:-hold] if hold else self.buf

            emitted = self._extract_sentence(work)
            if emitted is None:
                break
            sentence, consumed = emitted
            self.buf = self.buf[consumed:]
            if sentence:
                out.append(sentence)

        return out

    def flush(self) -> list[str]:
        out: list[str] = []
        if not self.in_code and self.buf.strip():
            cleaned = self._clean_prose(self.buf)
            if cleaned:
                out.append(cleaned)
        self.buf = ""
        self.in_code = False
        return out

    def _extract_sentence(self, text: str) -> tuple[str, int] | None:
        for m in self.SENT_END_RE.finditer(text):
            end_pos = m.start()
            punct = m.group(1)
            if end_pos < self.min_chars:
                continue
            if punct == ".":
                before = text[:end_pos].rstrip()
                last_tok = re.split(r"[\s(\[\"'`]+", before)[-1] if before else ""
                if last_tok.lower() in self.ABBREVS or "." in last_tok or re.fullmatch(r"\d{1,2}", last_tok):
                    continue
            if text[: m.end()].count("`") % 2 == 1:
                continue
            candidate = self._clean_prose(text[: m.end()])
            if candidate:
                return candidate, m.end()

        nl = text.find("\n")
        if nl != -1 and nl >= 32 and text[:nl].count("`") % 2 == 0:
            candidate = self._clean_prose(text[: nl + 1])
            return candidate, nl + 1

        if len(text) >= self.max_chars:
            sp = text.rfind(" ", 0, self.max_chars)
            if sp >= self.min_chars:
                candidate = self._clean_prose(text[: sp + 1])
                return candidate, sp + 1
        return None

    @staticmethod
    def _clean_prose(text: str) -> str:
        s = re.sub(r"`([^`]+)`", r"\1", text)
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
        s = re.sub(r"^[#*>\-\s]+", "", s, flags=re.MULTILINE)
        s = s.replace("**", "").replace("*", "").replace("`", "")
        s = re.sub(r"\s+", " ", s).strip()
        return s


class SpeechCoordinator(QObject):
    """Pipelined sentence TTS: synthesizes sentence N+1 while playing sentence N."""

    error_occurred = pyqtSignal(str)
    speaking_changed = pyqtSignal(bool)

    IDLE_UNLOAD_SEC = 60.0

    def __init__(self):
        super().__init__()
        self._lock = threading.Lock()
        self._gen = 0
        self._closing = False
        self._synthesizing = False
        self._playing = False
        self._synth_q: queue.Queue = queue.Queue()
        self._play_q: queue.Queue = queue.Queue(maxsize=2)
        self._play_proc: subprocess.Popen | None = None
        self._kokoro_proc: subprocess.Popen | None = None
        self._kokoro_last_used = 0.0

        self._synth_thread = threading.Thread(target=self._synth_loop, daemon=True)
        self._play_thread = threading.Thread(target=self._play_loop, daemon=True)
        self._synth_thread.start()
        self._play_thread.start()

    def _emit_speaking_if_idle(self) -> None:
        if not self._synthesizing and not self._playing and self._synth_q.empty() and self._play_q.empty():
            self.speaking_changed.emit(False)

    def enqueue(self, text: str, engine: str, voice_ref: str, lang: str = "en-us") -> None:
        text = text.strip()
        if not text:
            return
        with self._lock:
            gen = self._gen
        self._synth_q.put((gen, text, engine, voice_ref, lang))
        self.speaking_changed.emit(True)

    def interrupt(self) -> None:
        with self._lock:
            self._gen += 1
            proc = self._play_proc
        while True:
            try:
                self._synth_q.get_nowait()
            except queue.Empty:
                break
        while True:
            try:
                _, tmp_dir, _ = self._play_q.get_nowait()
                shutil.rmtree(tmp_dir, ignore_errors=True)
            except queue.Empty:
                break
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self.speaking_changed.emit(False)

    def shutdown_kokoro(self) -> None:
        with self._lock:
            proc = self._kokoro_proc
            self._kokoro_proc = None
        if proc and proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.write(json.dumps({"cmd": "quit"}) + "\n")
                    proc.stdin.flush()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def shutdown(self) -> None:
        self._closing = True
        self.interrupt()
        self.shutdown_kokoro()

    def _ensure_kokoro(self) -> subprocess.Popen | None:
        with self._lock:
            proc = self._kokoro_proc
        if proc and proc.poll() is None:
            return proc
        if not (Path(KOKORO_PY).is_file() and KOKORO_MODEL.is_file() and KOKORO_VOICES_BIN.is_file()):
            self.error_occurred.emit("Kokoro not installed. Use 'Install Kokoro' in Models & GPU.")
            return None
        try:
            proc = subprocess.Popen(
                [KOKORO_PY, KOKORO_WORKER],
                shell=False,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
            ready_line = proc.stdout.readline() if proc.stdout else ""
            if not ready_line:
                err = proc.stderr.read()[-400:] if proc.stderr else "no stdout"
                self.error_occurred.emit(f"Kokoro failed to start: {err}")
                proc.kill()
                return None
            info = json.loads(ready_line)
            if not info.get("ready"):
                self.error_occurred.emit(f"Kokoro init error: {info.get('error', 'unknown')}")
                proc.kill()
                return None
            with self._lock:
                self._kokoro_proc = proc
                self._kokoro_last_used = time.monotonic()
            return proc
        except Exception as exc:
            self.error_occurred.emit(f"Kokoro launch error: {exc}")
            return None

    def _synth_kokoro(self, text: str, voice_id: str, lang: str, out_wav: Path) -> bool:
        proc = self._ensure_kokoro()
        if not proc or not proc.stdin or not proc.stdout:
            return False
        try:
            req = json.dumps({"text": text, "voice": voice_id, "lang": lang, "out": str(out_wav)})
            proc.stdin.write(req + "\n")
            proc.stdin.flush()
            resp_line = proc.stdout.readline()
            if not resp_line:
                self.shutdown_kokoro()
                self.error_occurred.emit("Kokoro worker exited unexpectedly.")
                return False
            resp = json.loads(resp_line)
            with self._lock:
                self._kokoro_last_used = time.monotonic()
            if not resp.get("ok"):
                self.error_occurred.emit(f"Kokoro synth failed: {resp.get('error', 'unknown')}")
                return False
            return out_wav.is_file()
        except Exception as exc:
            self.shutdown_kokoro()
            self.error_occurred.emit(f"Kokoro IPC error: {exc}")
            return False

    def _synth_piper(self, text: str, voice_onnx: Path, tmp_dir: str, out_wav: Path) -> bool:
        in_txt = Path(tmp_dir) / "in.txt"
        in_txt.write_text(text, encoding="utf-8")
        res = subprocess.run(
            [PIPER_PY, "-m", "piper_tts", "-m", str(voice_onnx), "--input-file", str(in_txt), "-f", str(out_wav)],
            shell=False,
            capture_output=True,
            text=True,
            timeout=90,
        )
        if res.returncode != 0 or not out_wav.is_file():
            self.error_occurred.emit(f"Piper failed: {res.stderr.strip()[-400:]}")
            return False
        return True

    def _synth_loop(self) -> None:
        while not self._closing:
            try:
                gen, text, engine, voice_ref, lang = self._synth_q.get(timeout=1.0)
            except queue.Empty:
                with self._lock:
                    proc = self._kokoro_proc
                    idle = time.monotonic() - self._kokoro_last_used
                if proc and idle > self.IDLE_UNLOAD_SEC:
                    self.shutdown_kokoro()
                continue

            with self._lock:
                if gen != self._gen:
                    self._emit_speaking_if_idle()
                    continue
                self._synthesizing = True

            tmp_dir = tempfile.mkdtemp(prefix="agora-tts-")
            out_wav = Path(tmp_dir) / "seg.wav"
            ok = False
            try:
                if engine == "kokoro":
                    ok = self._synth_kokoro(text, voice_ref, lang, out_wav)
                else:
                    ok = self._synth_piper(text, Path(voice_ref), tmp_dir, out_wav)
            except Exception as exc:
                self.error_occurred.emit(f"TTS error: {exc}")

            if not ok:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                with self._lock:
                    self._synthesizing = False
                    self._emit_speaking_if_idle()
                continue

            queued = False
            while not self._closing:
                with self._lock:
                    if gen != self._gen:
                        break
                try:
                    self._play_q.put((gen, tmp_dir, out_wav), timeout=0.1)
                    queued = True
                    break
                except queue.Full:
                    continue

            if not queued:
                shutil.rmtree(tmp_dir, ignore_errors=True)

            with self._lock:
                self._synthesizing = False
                self._emit_speaking_if_idle()

    def _play_loop(self) -> None:
        while not self._closing:
            try:
                gen, tmp_dir, out_wav = self._play_q.get(timeout=1.0)
            except queue.Empty:
                continue

            with self._lock:
                if gen != self._gen:
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                    self._emit_speaking_if_idle()
                    continue
                self._playing = True

            try:
                player = shutil.which("pw-play") if pipewire_ready() else shutil.which("aplay")
                if not player:
                    self.error_occurred.emit("Neither a running PipeWire server nor aplay found.")
                else:
                    proc = subprocess.Popen(
                        [player, str(out_wav)],
                        shell=False,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    with self._lock:
                        self._play_proc = proc
                    proc.wait(timeout=120)
            except Exception as exc:
                self.error_occurred.emit(f"Audio playback error: {exc}")
            finally:
                with self._lock:
                    self._play_proc = None
                    self._playing = False
                shutil.rmtree(tmp_dir, ignore_errors=True)
                self._emit_speaking_if_idle()


class UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, sock_path: str, timeout: int = 120):
        super().__init__("localhost", timeout=timeout)
        self._sock_path = sock_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._sock_path)
        self.sock = sock


class WebSearchWorker(QThread):
    finished_search = pyqtSignal(int, object)

    def __init__(self, req_id: int, query: str, max_results: int = 5):
        super().__init__()
        self.req_id = req_id
        self.query = query
        self.max_results = max_results

    def run(self) -> None:
        outcome = agora_web_search.search_web(self.query, max_results=self.max_results)
        self.finished_search.emit(self.req_id, outcome)


class LLMStreamWorker(QThread):
    token_received = pyqtSignal(int, str)
    finished_reply = pyqtSignal(int, str)
    error_occurred = pyqtSignal(int, str)

    def __init__(self, req_id: int, messages: list[dict], max_tokens: int = 768):
        super().__init__()
        self.req_id = req_id
        self.messages = messages
        self.max_tokens = max_tokens
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        if not Path(SOCK_PATH).exists():
            self.error_occurred.emit(self.req_id, "LLM socket not found (/run/agora-llm/llm.sock). Check Models & GPU tab.")
            return
        full_text: list[str] = []
        conn = None
        try:
            conn = UnixHTTPConnection(SOCK_PATH, timeout=180)
            payload = json.dumps({
                "messages": self.messages,
                "max_tokens": self.max_tokens,
                "stream": True,
                "temperature": 0.4,
            }).encode("utf-8")
            conn.request("POST", "/v1/chat/completions", body=payload, headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            if resp.status != 200:
                body = resp.read(512).decode("utf-8", errors="replace")
                self.error_occurred.emit(self.req_id, f"Server returned HTTP {resp.status}: {body}")
                return
            while not self._stop:
                line = resp.readline()
                if not line:
                    break
                decoded = line.decode("utf-8", errors="replace").strip()
                if not decoded.startswith("data:"):
                    continue
                data_str = decoded[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    evt = json.loads(data_str)
                    delta = evt["choices"][0].get("delta", {})
                    chunk = delta.get("content") or ""
                    if chunk:
                        full_text.append(chunk)
                        self.token_received.emit(self.req_id, chunk)
                except Exception:
                    continue
            self.finished_reply.emit(self.req_id, "".join(full_text))
        except Exception as exc:
            self.error_occurred.emit(self.req_id, f"LLM stream error: {exc}")
        finally:
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass


class WhisperWorker(QThread):
    transcribed = pyqtSignal(str)
    error_occurred = pyqtSignal(str)

    def __init__(self, wav_path: Path, model_path: Path):
        super().__init__()
        self.wav_path = wav_path
        self.model_path = model_path

    def run(self) -> None:
        prefix = self.wav_path.with_suffix("")
        txt_file = Path(str(prefix) + ".txt")
        try:
            res = subprocess.run(
                [
                    WHISPER_BIN,
                    "-m", str(self.model_path),
                    "-f", str(self.wav_path),
                    "--output-txt",
                    "--output-file", str(prefix),
                    "--no-prints",
                ],
                shell=False,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if res.returncode != 0:
                self.error_occurred.emit(f"whisper-cli failed: {res.stderr.strip()}")
                return
            text = txt_file.read_text(encoding="utf-8", errors="replace").strip() if txt_file.is_file() else ""
            text = re.sub(r"\[(?:BLANK_AUDIO|SILENCE|INAUDIBLE|NOISE|MUSIC)\]", "", text, flags=re.IGNORECASE)
            text = re.sub(r"\((?:blank audio|silence|no audio)\)", "", text, flags=re.IGNORECASE)
            self.transcribed.emit(re.sub(r"\s+", " ", text).strip())
        except Exception as exc:
            self.error_occurred.emit(f"STT error: {exc}")
        finally:
            self.wav_path.unlink(missing_ok=True)
            txt_file.unlink(missing_ok=True)


class CodeCard(QFrame):
    def __init__(self, lang: str, code: str):
        super().__init__()
        self.setObjectName("codeCard")
        self._code = code
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = QFrame()
        hdr.setObjectName("codeHeader")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(8, 3, 8, 3)
        lbl = QLabel(lang or "code")
        lbl.setStyleSheet("color:#a0a0a8;font-family:monospace;font-size:11px;background:transparent;")
        hl.addWidget(lbl)
        hl.addStretch()
        self.btn = QPushButton("Copy")
        self.btn.setObjectName("copyBtn")
        self.btn.clicked.connect(self._copy)
        hl.addWidget(self.btn)
        lay.addWidget(hdr)

        body = QLabel(code)
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.setWordWrap(True)
        body.setStyleSheet(
            "background:#0e0e0e;color:#7ee787;font-family:monospace;font-size:12px;padding:8px;"
        )
        lay.addWidget(body)

    def _copy(self) -> None:
        QApplication.clipboard().setText(self._code)
        self.btn.setText("Copied!")
        QTimer.singleShot(1500, lambda: self.btn.setText("Copy"))


class SourcesCard(QFrame):
    """Copyable web source list kept strictly caged (no external link launches)."""

    def __init__(self, sources: list[agora_web_search.SearchResult], engine: str = "ddg"):
        super().__init__()
        self.setObjectName("sourcesCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = QFrame()
        hdr.setObjectName("sourcesHeader")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(8, 3, 8, 3)
        lbl = QLabel(f"Web Sources ({engine} via agora-ns — open in caged browser)")
        lbl.setStyleSheet("color:#e06c3a;font-size:11px;font-weight:bold;background:transparent;")
        hl.addWidget(lbl)
        hl.addStretch()
        lay.addWidget(hdr)

        for idx, item in enumerate(sources, 1):
            row = QHBoxLayout()
            row.setContentsMargins(8, 4, 8, 4)
            row.setSpacing(6)
            short_url = item.url if len(item.url) <= 68 else item.url[:65] + "…"
            txt = QLabel(f"[{idx}] {item.title}\n{short_url}")
            txt.setTextFormat(Qt.TextFormat.PlainText)
            txt.setWordWrap(True)
            txt.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            txt.setStyleSheet("color:#c8c8d0;font-size:11px;background:transparent;")
            btn = QPushButton("Copy URL")
            btn.setObjectName("copyBtn")
            btn.clicked.connect(lambda _=False, u=item.url, b=btn: self._copy(u, b))
            row.addWidget(txt, 1)
            row.addWidget(btn)
            lay.addLayout(row)

    @staticmethod
    def _copy(url: str, btn: QPushButton) -> None:
        QApplication.clipboard().setText(url)
        btn.setText("Copied!")
        QTimer.singleShot(1500, lambda: btn.setText("Copy URL"))


class MessageBubble(QFrame):
    def __init__(self, role: str, text: str):
        super().__init__()
        self.role = role
        self._sources: list[agora_web_search.SearchResult] = []
        self._source_engine = ""
        self.setObjectName("userBubble" if role == "user" else "botBubble")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(10, 8, 10, 8)
        self.lay.setSpacing(6)
        self.set_text(text)

    def set_sources(self, sources: list[agora_web_search.SearchResult], engine: str = "ddg") -> None:
        self._sources = list(sources)
        self._source_engine = engine

    def set_text(self, text: str) -> None:
        while self.lay.count():
            item = self.lay.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        who = QLabel("You" if self.role == "user" else "Agora Assistant")
        who.setStyleSheet(
            f"color:{'#7ee787' if self.role == 'user' else '#a0a0a8'};"
            "font-size:10px;font-weight:bold;background:transparent;"
        )
        self.lay.addWidget(who)

        if self.role == "user":
            lbl = QLabel(text)
            lbl.setTextFormat(Qt.TextFormat.PlainText)
            lbl.setWordWrap(True)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lbl.setStyleSheet("background:transparent;")
            self.lay.addWidget(lbl)
            return

        for kind, lang, body in split_markdown_segments(text):
            if kind == "code":
                self.lay.addWidget(CodeCard(lang, body))
            elif body.strip():
                lbl = QLabel(render_prose_html(body))
                lbl.setTextFormat(Qt.TextFormat.RichText)
                lbl.setOpenExternalLinks(False)
                lbl.setWordWrap(True)
                lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                lbl.setStyleSheet("background:transparent;")
                self.lay.addWidget(lbl)

        if self._sources:
            self.lay.addWidget(SourcesCard(self._sources, self._source_engine))


class AgoraAssistantWindow(QWidget):
    def __init__(self, tray: QSystemTrayIcon):
        super().__init__()
        self.tray = tray
        self.setWindowTitle("Agora OS — Local AI Assistant")
        # Utility/Tool window: compact titlebar + close button, requests skip-taskbar
        # on X11/Muffin so opening the assistant doesn't crowd the panel window list.
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.resize(540, 720)
        self.setStyleSheet(DARK_QSS)
        self.setWindowIcon(make_tray_icon("#35a854"))

        self.history: list[dict] = []
        self.current_cfg: dict = load_cfg()
        self._req_id = 0
        self.web_worker: WebSearchWorker | None = None
        self.stream_worker: LLMStreamWorker | None = None
        self.sentence_splitter: SentenceStreamSplitter | None = None
        self.active_bot_bubble: MessageBubble | None = None
        self.active_bot_text = ""
        self._pending_prompt = ""
        self.render_dirty = False
        self.render_timer = QTimer(self)
        self.render_timer.setInterval(90)
        self.render_timer.timeout.connect(self._flush_stream_render)

        self.rec_proc: subprocess.Popen | None = None
        self.rec_wav: Path | None = None
        self.rec_err: Path | None = None
        self.whisper_worker: WhisperWorker | None = None
        self.ctl_proc: QProcess | None = None

        self.speech = SpeechCoordinator()
        self.speech.error_occurred.connect(lambda m: self.log_box.appendPlainText(f"[TTS] {m}"))
        self.speech.speaking_changed.connect(self._on_speaking_changed)

        self._build_ui()
        self.refresh_status()

        self.health_timer = QTimer(self)
        self.health_timer.setInterval(8000)
        self.health_timer.timeout.connect(self._poll_health)
        self.health_timer.start()
        self._poll_health()

        if not CONFIG_PATH.is_file():
            self.tabs.setCurrentIndex(1)

    def _position_bottom_right(self, margin: int = 12) -> None:
        screen = QApplication.screenAt(QCursor.pos()) or self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        geo = self.geometry()
        frame = self.frameGeometry()

        dh = frame.height() - geo.height()
        dw = frame.width() - geo.width()
        if (0 < dh < 120) or (0 < dw < 60):
            top_pad = max(0, geo.top() - frame.top())
            bottom_pad = max(0, frame.bottom() - geo.bottom())
            left_pad = max(0, geo.left() - frame.left())
            right_pad = max(0, frame.right() - geo.right())
            self._wm_pads = (top_pad, bottom_pad, left_pad, right_pad)
        else:
            top_pad, bottom_pad, left_pad, right_pad = getattr(self, "_wm_pads", (28, 2, 2, 2))

        max_h = max(420, avail.height() - top_pad - bottom_pad - margin * 2)
        max_w = max(420, avail.width() - left_pad - right_pad - margin * 2)
        w = min(self.width(), max_w)
        h = min(self.height(), max_h)

        client_x = avail.right() - margin - right_pad - w + 1
        client_y = avail.bottom() - margin - bottom_pad - h + 1
        client_x = max(avail.left() + margin + left_pad, client_x)
        client_y = max(avail.top() + margin + top_pad, client_y)

        if geo.x() != client_x or geo.y() != client_y or geo.width() != w or geo.height() != h:
            self.setGeometry(client_x, client_y, w, h)

    def _reanchor_if_visible(self) -> None:
        if self.isVisible():
            self._position_bottom_right()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not event.spontaneous():
            self._position_bottom_right()
            QTimer.singleShot(60, self._reanchor_if_visible)
            QTimer.singleShot(180, self._reanchor_if_visible)

    def closeEvent(self, event) -> None:
        event.ignore()
        self.hide()

    def toggle_visible(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()
            self.activateWindow()

    def _on_speaking_changed(self, active: bool) -> None:
        self.shush_btn.setEnabled(active)

    def _is_busy(self) -> bool:
        return bool(
            (self.web_worker and self.web_worker.isRunning())
            or (self.stream_worker and self.stream_worker.isRunning())
        )

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet("color:#8b2c2c;font-size:14px;")
        self.status_lbl = QLabel("Checking /run/agora-llm/llm.sock…")
        self.status_lbl.setStyleSheet("color:#a0a0a8;font-size:11px;")
        hdr.addWidget(self.status_dot)
        hdr.addWidget(self.status_lbl, 1)
        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(self._clear_chat)
        hdr.addWidget(clear_btn)
        root.addLayout(hdr)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # --- TAB 1: CHAT ---
        chat_tab = QWidget()
        cl = QVBoxLayout(chat_tab)
        cl.setContentsMargins(6, 6, 6, 6)
        cl.setSpacing(6)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.msg_container = QWidget()
        self.msg_layout = QVBoxLayout(self.msg_container)
        self.msg_layout.setContentsMargins(4, 4, 4, 4)
        self.msg_layout.setSpacing(8)
        self.msg_layout.addStretch()
        self.scroll.setWidget(self.msg_container)
        cl.addWidget(self.scroll, 1)

        toggles = QHBoxLayout()
        self.rag_chk = QCheckBox("Docs")
        self.rag_chk.setChecked(True)
        self.rag_chk.setToolTip("Include local Agora OS docs (FTS5 RAG from /opt/agora/docs/)")
        self.web_chk = QCheckBox("Web")
        self.web_chk.setObjectName("webToggle")
        self.web_chk.setChecked(False)
        self.web_chk.setToolTip(
            "Single-shot SearXNG web search via agora-connect (auto-resets off after send)"
        )
        self.auto_send_chk = QCheckBox("Auto-Send")
        self.auto_send_chk.setChecked(True)
        self.auto_send_chk.setToolTip("Automatically send transcribed microphone prompt")
        self.speak_chk = QCheckBox("Speak")
        self.speak_chk.setToolTip("Stream reply sentences aloud using Piper or Kokoro")
        self.speak_chk.toggled.connect(lambda on: None if on else self.speech.interrupt())
        self.shush_btn = QPushButton("Mute")
        self.shush_btn.setEnabled(False)
        self.shush_btn.setToolTip("Stop current voice playback")
        self.shush_btn.clicked.connect(self.speech.interrupt)
        toggles.addWidget(self.rag_chk)
        toggles.addWidget(self.web_chk)
        toggles.addWidget(self.auto_send_chk)
        toggles.addWidget(self.speak_chk)
        toggles.addStretch()
        toggles.addWidget(self.shush_btn)
        cl.addLayout(toggles)

        row = QHBoxLayout()
        self.mic_btn = QPushButton("Mic")
        self.mic_btn.setToolTip("Push-to-talk (whisper-cli)")
        self.mic_btn.clicked.connect(self._toggle_mic)
        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("Ask about Agora OS, Linux commands, nftables…")
        self.input_box.returnPressed.connect(self._send_message)
        self.send_btn = QPushButton("Send")
        self.send_btn.setObjectName("primary")
        self.send_btn.clicked.connect(self._send_message)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_generation)
        row.addWidget(self.mic_btn)
        row.addWidget(self.input_box, 1)
        row.addWidget(self.send_btn)
        row.addWidget(self.stop_btn)
        cl.addLayout(row)
        self.tabs.addTab(chat_tab, "Chat")

        # --- TAB 2: MODELS, VOICES & GPU (scrollable) ---
        cfg_outer = QScrollArea()
        cfg_outer.setWidgetResizable(True)
        cfg_tab = QWidget()
        sl = QVBoxLayout(cfg_tab)
        sl.setContentsMargins(10, 10, 10, 10)
        sl.setSpacing(8)

        self.rec_lbl = QLabel("Detecting RAM & CPU…")
        self.rec_lbl.setWordWrap(True)
        self.rec_lbl.setStyleSheet("color:#7ee787;background:#181818;border:1px solid #2d4e35;padding:6px;border-radius:3px;")
        sl.addWidget(self.rec_lbl)

        sl.addWidget(QLabel("LLM Model (Download or Switch)"))
        llm_row = QHBoxLayout()
        self.llm_combo = QComboBox()
        self.llm_combo.addItem("Auto (Recommended for RAM)", "auto")
        self.llm_combo.addItem("Gemma 4 E2B-it Q4_K_M (~3.4 GB)", "e2b")
        self.llm_combo.addItem("Gemma 4 E4B-it Q4_K_M (~4.7 GiB)", "e4b")
        self.llm_combo.addItem("Gemma 4 12B-it Q4_K_M (~7.1 GB)", "12b")
        btn_fetch_llm = QPushButton("Download")
        btn_fetch_llm.setObjectName("primary")
        btn_fetch_llm.clicked.connect(self._download_recommended_or_selected)
        btn_byo_llm = QPushButton("Import .gguf…")
        btn_byo_llm.clicked.connect(self._import_custom_llm)
        llm_row.addWidget(self.llm_combo, 1)
        llm_row.addWidget(btn_fetch_llm)
        llm_row.addWidget(btn_byo_llm)
        sl.addLayout(llm_row)

        self.installed_llm_combo = QComboBox()
        apply_llm_btn = QPushButton("Use Installed")
        apply_llm_btn.clicked.connect(self._apply_installed_llm)
        inst_row = QHBoxLayout()
        inst_row.addWidget(self.installed_llm_combo, 1)
        inst_row.addWidget(apply_llm_btn)
        sl.addLayout(inst_row)

        sl.addWidget(QLabel("Whisper STT & Piper Voices (Fast CPU TTS)"))
        voice_row = QHBoxLayout()
        self.whisper_combo = QComboBox()
        self.whisper_combo.addItem("Whisper: Auto", "auto")
        self.whisper_combo.addItem("Whisper: tiny.en (75 MiB)", "tiny.en")
        self.whisper_combo.addItem("Whisper: base.en (142 MiB)", "base.en")
        self.whisper_combo.addItem("Whisper: small.en (466 MiB)", "small.en")
        self.voice_dl_combo = QComboBox()
        self.voice_dl_combo.addItem("Piper: Both (Female + Male)", "both")
        self.voice_dl_combo.addItem("Piper: Female (Lessac)", "female")
        self.voice_dl_combo.addItem("Piper: Male (Ryan)", "male")
        voice_row.addWidget(self.whisper_combo, 1)
        voice_row.addWidget(self.voice_dl_combo, 1)
        sl.addLayout(voice_row)

        active_v_row = QHBoxLayout()
        self.installed_voice_combo = QComboBox()
        btn_use_voice = QPushButton("Use Piper Voice")
        btn_use_voice.clicked.connect(self._apply_installed_voice)
        btn_byo_voice = QPushButton("Import .onnx…")
        btn_byo_voice.clicked.connect(self._import_custom_voice)
        active_v_row.addWidget(self.installed_voice_combo, 1)
        active_v_row.addWidget(btn_use_voice)
        active_v_row.addWidget(btn_byo_voice)
        sl.addLayout(active_v_row)

        sl.addWidget(QLabel("TTS Engine & Kokoro-82M (Natural Male + Female Voices)"))
        eng_row = QHBoxLayout()
        self.engine_combo = QComboBox()
        self.engine_combo.addItem("Piper (Fast CPU)", "piper")
        self.engine_combo.addItem("Kokoro-82M (Natural)", "kokoro")
        btn_apply_eng = QPushButton("Apply Engine")
        btn_apply_eng.clicked.connect(self._apply_tts_engine)
        btn_install_kokoro = QPushButton("Use Kokoro (Install F+M)")
        btn_install_kokoro.setObjectName("primary")
        btn_install_kokoro.clicked.connect(self._install_kokoro)
        eng_row.addWidget(self.engine_combo, 1)
        eng_row.addWidget(btn_apply_eng)
        eng_row.addWidget(btn_install_kokoro)
        sl.addLayout(eng_row)

        k_row = QHBoxLayout()
        self.kokoro_status_lbl = QLabel("Kokoro: checking…")
        self.kokoro_status_lbl.setStyleSheet("color:#a0a0a8;font-size:11px;")
        self.kokoro_voice_combo = QComboBox()
        self.kokoro_voice_combo.addItem("Female — Heart (af_heart)", "af_heart")
        self.kokoro_voice_combo.addItem("Male — Michael (am_michael)", "am_michael")
        btn_use_kokoro = QPushButton("Use Kokoro Voice")
        btn_use_kokoro.clicked.connect(self._apply_kokoro_voice)
        k_row.addWidget(self.kokoro_status_lbl)
        k_row.addWidget(self.kokoro_voice_combo, 1)
        k_row.addWidget(btn_use_kokoro)
        sl.addLayout(k_row)

        opts_row = QHBoxLayout()
        self.thinking_chk = QCheckBox("Thinking mode (slower on CPU)")
        self.thinking_chk.toggled.connect(self._toggle_thinking)
        self.backend_combo = QComboBox()
        self.backend_combo.addItems(["cpu", "vulkan", "cuda"])
        btn_backend = QPushButton("Switch Backend")
        btn_backend.clicked.connect(self._apply_backend)
        opts_row.addWidget(self.thinking_chk)
        opts_row.addStretch()
        opts_row.addWidget(self.backend_combo)
        opts_row.addWidget(btn_backend)
        sl.addLayout(opts_row)

        gpu_row = QHBoxLayout()
        btn_vulkan = QPushButton("Setup Vulkan GPU (AMD / Intel / NVIDIA)")
        btn_vulkan.clicked.connect(lambda: self._setup_gpu("vulkan"))
        btn_cuda = QPushButton("Setup CUDA GPU (NVIDIA)")
        btn_cuda.clicked.connect(lambda: self._setup_gpu("cuda"))
        gpu_row.addWidget(btn_vulkan)
        gpu_row.addWidget(btn_cuda)
        sl.addLayout(gpu_row)

        sl.addWidget(QLabel("Operation Log"))
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMinimumHeight(150)
        self.log_box.setStyleSheet("background:#0e0e0e;color:#7ee787;font-family:monospace;font-size:11px;")
        sl.addWidget(self.log_box, 1)

        cfg_outer.setWidget(cfg_tab)
        self.tabs.addTab(cfg_outer, "Models & GPU")

    def refresh_status(self) -> None:
        self.current_cfg = load_cfg()
        res = subprocess.run([CTL_BIN, "status", "--json"], capture_output=True, text=True, shell=False)
        if res.returncode != 0:
            self.rec_lbl.setText("Install /usr/local/sbin/agora-llm-ctl to manage models.")
            return
        try:
            data = json.loads(res.stdout)
        except Exception:
            return
        rec = data.get("recommendation", {})
        self.rec_lbl.setText(
            f"Detected: {rec.get('ram_total_gib')} GiB RAM / {rec.get('cpu_cores')} cores  |  "
            f"Auto-select: {rec.get('recommended_llm', '?').upper()} + {rec.get('recommended_whisper')}  —  "
            f"{rec.get('note', '')}"
        )
        cfg = data.get("config") or {}
        self.current_cfg = cfg

        self.installed_llm_combo.clear()
        for m in data.get("installed_models", []):
            self.installed_llm_combo.addItem(m, m)
        if cfg.get("llm_file"):
            idx = self.installed_llm_combo.findData(cfg["llm_file"])
            if idx >= 0:
                self.installed_llm_combo.setCurrentIndex(idx)

        self.installed_voice_combo.clear()
        for v in data.get("installed_voices", []):
            tag = " (Female)" if "lessac" in v else (" (Male)" if "ryan" in v else "")
            self.installed_voice_combo.addItem(f"{v}{tag}", v)
        if cfg.get("piper_voice"):
            idx = self.installed_voice_combo.findData(cfg["piper_voice"])
            if idx >= 0:
                self.installed_voice_combo.setCurrentIndex(idx)

        kokoro_ready = bool(data.get("kokoro_ready", False))
        self.kokoro_status_lbl.setText("Kokoro: Ready" if kokoro_ready else "Kokoro: Not installed")
        self.kokoro_status_lbl.setStyleSheet(
            f"color:{'#7ee787' if kokoro_ready else '#e06c3a'};font-size:11px;"
        )

        e_idx = self.engine_combo.findData(cfg.get("tts_engine", "piper"))
        if e_idx >= 0:
            self.engine_combo.setCurrentIndex(e_idx)

        k_idx = self.kokoro_voice_combo.findData(cfg.get("kokoro_voice", "af_heart"))
        if k_idx >= 0:
            self.kokoro_voice_combo.setCurrentIndex(k_idx)

        self.thinking_chk.blockSignals(True)
        self.thinking_chk.setChecked(bool(cfg.get("thinking", False)))
        self.thinking_chk.blockSignals(False)

        b_idx = self.backend_combo.findText(str(cfg.get("backend", "cpu")))
        if b_idx >= 0:
            self.backend_combo.setCurrentIndex(b_idx)

    def _poll_health(self) -> None:
        if not Path(SOCK_PATH).exists():
            self.status_dot.setStyleSheet("color:#8b2c2c;")
            self.status_lbl.setText("Offline — no active model socket")
            self.tray.setIcon(make_tray_icon("#8b2c2c"))
            return
        try:
            conn = UnixHTTPConnection(SOCK_PATH, timeout=2)
            conn.request("GET", "/health")
            status = conn.getresponse().status
            conn.close()
        except Exception:
            status = 0
        cfg = self.current_cfg or load_cfg()
        model_label = cfg.get("llm_file", "model")
        backend_label = str(cfg.get("backend", "cpu")).upper()
        tts_eng = cfg.get("tts_engine", "piper")
        tts_tag = f"Kokoro:{cfg.get('kokoro_voice', 'af_heart')}" if tts_eng == "kokoro" else "Piper"
        if status == 200:
            self.status_dot.setStyleSheet("color:#35a854;")
            self.status_lbl.setText(f"Online ({backend_label}) · {model_label} · {tts_tag}")
            self.tray.setIcon(make_tray_icon("#35a854"))
        elif status == 503:
            self.status_dot.setStyleSheet("color:#e06c3a;")
            self.status_lbl.setText(f"Loading model… ({model_label})")
            self.tray.setIcon(make_tray_icon("#e06c3a"))
        else:
            self.status_dot.setStyleSheet("color:#8b2c2c;")
            self.status_lbl.setText("Socket unresponsive")
            self.tray.setIcon(make_tray_icon("#8b2c2c"))

    def _run_ctl_async(self, args: list[str], title: str) -> None:
        if self.ctl_proc and self.ctl_proc.state() != QProcess.ProcessState.NotRunning:
            QMessageBox.information(self, "Busy", "Another model/GPU task is already running.")
            return
        self.log_box.appendPlainText(f"\n=== {title} ===")
        self.ctl_proc = QProcess(self)
        self.ctl_proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.ctl_proc.readyReadStandardOutput.connect(
            lambda: self.log_box.appendPlainText(
                bytes(self.ctl_proc.readAllStandardOutput()).decode("utf-8", errors="replace").rstrip("\n")
            )
        )
        self.ctl_proc.finished.connect(lambda code, _st: self._ctl_done(code))
        self.ctl_proc.start("pkexec", [CTL_BIN, *args])

    def _ctl_done(self, code: int) -> None:
        self.log_box.appendPlainText(f"[exit code: {code}]")
        self.speech.shutdown_kokoro()
        self.refresh_status()
        self._poll_health()

    def _download_recommended_or_selected(self) -> None:
        self._run_ctl_async(
            [
                "fetch",
                "--llm", self.llm_combo.currentData(),
                "--whisper", self.whisper_combo.currentData(),
                "--voice", self.voice_dl_combo.currentData(),
            ],
            "Downloading Models & Voices via agora-ns",
        )

    def _install_kokoro(self) -> None:
        reply = QMessageBox.question(
            self,
            "Install Kokoro-82M TTS",
            "This creates /opt/agora/llm/kokoro-venv (CPU onnxruntime, no PyTorch/CUDA) "
            "and downloads kokoro-v1.0.onnx (~310–340 MB) plus voices-v1.0.bin (~28 MB, "
            "includes female 'af_heart' and male 'am_michael').\n\nProceed?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            role = "male" if self.kokoro_voice_combo.currentData() == "am_michael" else "female"
            self._run_ctl_async(["install-kokoro", "--voice", role], "Installing Kokoro-82M (Female + Male)")

    def _apply_tts_engine(self) -> None:
        eng = self.engine_combo.currentData()
        self._run_ctl_async(["select", "--tts-engine", eng], f"Switching TTS engine -> {eng}")

    def _apply_kokoro_voice(self) -> None:
        vid = self.kokoro_voice_combo.currentData()
        self._run_ctl_async(
            ["select", "--tts-engine", "kokoro", "--kokoro-voice", vid],
            f"Switching Kokoro voice -> {vid}",
        )

    def _apply_installed_llm(self) -> None:
        fn = self.installed_llm_combo.currentData()
        if fn:
            self._run_ctl_async(["select", "--llm-file", fn], f"Switching LLM -> {fn}")

    def _apply_installed_voice(self) -> None:
        fn = self.installed_voice_combo.currentData()
        if fn:
            self._run_ctl_async(
                ["select", "--tts-engine", "piper", "--voice-file", fn],
                f"Switching Piper voice -> {fn}",
            )

    def _import_custom_llm(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select Custom GGUF Model", str(Path.home()), "GGUF Models (*.gguf)")
        if path:
            self._run_ctl_async(["import-llm", path], f"Importing {Path(path).name}")

    def _import_custom_voice(self) -> None:
        onnx_path, _ = QFileDialog.getOpenFileName(self, "Select Piper Voice ONNX", str(Path.home()), "Piper ONNX (*.onnx)")
        if not onnx_path:
            return
        sibling = Path(onnx_path + ".json")
        if sibling.is_file():
            self._run_ctl_async(["import-voice", onnx_path, str(sibling)], f"Importing voice {Path(onnx_path).name}")
            return
        json_path, _ = QFileDialog.getOpenFileName(self, "Select Matching .onnx.json Config", str(Path(onnx_path).parent), "JSON (*.json)")
        if json_path:
            self._run_ctl_async(["import-voice", onnx_path, json_path], f"Importing voice {Path(onnx_path).name}")

    def _toggle_thinking(self, checked: bool) -> None:
        self._run_ctl_async(["select", "--thinking", "on" if checked else "off"], f"Thinking mode -> {'on' if checked else 'off'}")

    def _apply_backend(self) -> None:
        backend = self.backend_combo.currentText()
        self._run_ctl_async(["select", "--backend", backend], f"Switching backend -> {backend}")

    def _setup_gpu(self, backend: str) -> None:
        reply = QMessageBox.question(
            self,
            f"Setup {backend.upper()} Backend",
            f"This will download {backend.upper()} dev packages via agora-ns, compile llama-server-{backend}, "
            f"and configure agora-llm.service.\n\nProceed?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_ctl_async(["setup-gpu", backend], f"Setting up {backend.upper()} GPU offload")

    def _append_bubble(self, role: str, text: str) -> MessageBubble:
        bubble = MessageBubble(role, text)
        self.msg_layout.insertWidget(self.msg_layout.count() - 1, bubble)
        QTimer.singleShot(30, lambda: self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum()))
        return bubble

    def _clear_chat(self) -> None:
        self._req_id += 1
        if self.stream_worker:
            self.stream_worker.stop()
        self.render_timer.stop()
        self.speech.interrupt()
        self.history.clear()
        self.active_bot_bubble = None
        self.sentence_splitter = None
        self.send_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        while self.msg_layout.count() > 1:
            item = self.msg_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _enqueue_tts(self, sentence: str) -> None:
        if not sentence.strip():
            return
        cfg = self.current_cfg or load_cfg()
        engine = cfg.get("tts_engine", "piper")
        if engine == "kokoro":
            if not (Path(KOKORO_PY).is_file() and KOKORO_MODEL.is_file() and KOKORO_VOICES_BIN.is_file()):
                self.log_box.appendPlainText("[TTS] Kokoro not installed.")
                return
            voice_id = cfg.get("kokoro_voice", "af_heart")
            lang = cfg.get("kokoro_lang", "en-gb" if voice_id.startswith("b") else "en-us")
            self.speech.enqueue(sentence, "kokoro", voice_id, lang)
        else:
            vfile = cfg.get("piper_voice")
            if not vfile or not (VOICES_DIR / vfile).is_file():
                return
            self.speech.enqueue(sentence, "piper", str(VOICES_DIR / vfile), "en-us")

    def _send_message(self) -> None:
        prompt = self.input_box.text().strip()
        if not prompt or self._is_busy():
            return

        use_web = self.web_chk.isChecked()
        # Single-shot auto-reset: next prompt starts offline again.
        if use_web:
            self.web_chk.setChecked(False)

        self.speech.interrupt()
        self.input_box.clear()
        self._append_bubble("user", prompt)

        self._req_id += 1
        req_id = self._req_id
        self._pending_prompt = prompt
        self.active_bot_text = ""
        self.send_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)

        if use_web:
            self.active_bot_bubble = self._append_bubble("assistant", "Searching SearXNG via `agora-ns`…")
            self.web_worker = WebSearchWorker(req_id, prompt, max_results=5)
            self.web_worker.finished_search.connect(self._on_web_done)
            self.web_worker.start()
            return

        self.active_bot_bubble = self._append_bubble("assistant", "…")
        self._start_llm(req_id, prompt, None)

    def _on_web_done(self, req_id: int, outcome: agora_web_search.SearchOutcome) -> None:
        if req_id != self._req_id:
            return
        if not outcome.ok:
            if self.active_bot_bubble:
                self.active_bot_bubble.set_text(
                    f"**Web search failed:** {outcome.error}\n\n"
                    "No answer was generated from stale local weights. "
                    "Send again without **Web** to answer offline, or re-enable **Web** to retry."
                )
            if not self.input_box.text().strip() and self._pending_prompt:
                self.input_box.setText(self._pending_prompt)
            self.send_btn.setEnabled(True)
            self.stop_btn.setEnabled(False)
            return

        if self.active_bot_bubble:
            self.active_bot_bubble.set_sources(outcome.results, outcome.engine)
            self.active_bot_bubble.set_text(f"Found {len(outcome.results)} results via `{outcome.engine}`. Generating…")
        self._start_llm(req_id, self._pending_prompt, outcome)

    def _start_llm(
        self,
        req_id: int,
        prompt: str,
        web_outcome: agora_web_search.SearchOutcome | None,
    ) -> None:
        sys_prompt = (
            "You are the offline Agora OS desktop assistant. Give concise, accurate Linux answers. "
            "Put shell commands in fenced ```bash blocks. Remember the root desktop namespace is loopback-only "
            "and clearnet/apt/git commands run via `agora-connect`."
        )
        if self.rag_chk.isChecked():
            ctx = agora_docs_rag.search_docs(prompt)
            if ctx:
                sys_prompt += "\n\nRelevant Agora OS docs:\n" + ctx

        if web_outcome is not None and web_outcome.ok:
            web_ctx = agora_web_search.format_for_prompt(web_outcome)
            if web_ctx:
                sys_prompt += "\n\n" + web_ctx

        self.history.append({"role": "user", "content": prompt})
        trimmed = self.history[-8:]
        messages = [{"role": "system", "content": sys_prompt}, *trimmed]

        self.sentence_splitter = SentenceStreamSplitter()
        self.stream_worker = LLMStreamWorker(req_id, messages)
        self.stream_worker.token_received.connect(self._on_token)
        self.stream_worker.finished_reply.connect(self._on_reply_done)
        self.stream_worker.error_occurred.connect(self._on_reply_error)
        self.render_timer.start()
        self.stream_worker.start()

    def _on_token(self, req_id: int, chunk: str) -> None:
        if req_id != self._req_id:
            return
        self.active_bot_text += chunk
        self.render_dirty = True
        if self.speak_chk.isChecked() and self.sentence_splitter:
            for sentence in self.sentence_splitter.feed(chunk):
                self._enqueue_tts(sentence)

    def _flush_stream_render(self) -> None:
        if self.render_dirty and self.active_bot_bubble:
            self.active_bot_bubble.set_text(self.active_bot_text)
            self.render_dirty = False
            self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum())

    def _on_reply_done(self, req_id: int, full: str) -> None:
        if req_id != self._req_id:
            return
        self.render_timer.stop()
        if self.active_bot_bubble:
            self.active_bot_bubble.set_text(full or "(empty response)")
        self.history.append({"role": "assistant", "content": full})
        self.send_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum())
        if self.speak_chk.isChecked() and self.sentence_splitter:
            for sentence in self.sentence_splitter.flush():
                self._enqueue_tts(sentence)
        self.sentence_splitter = None

    def _on_reply_error(self, req_id: int, msg: str) -> None:
        if req_id != self._req_id:
            return
        self.render_timer.stop()
        self.sentence_splitter = None
        if self.active_bot_bubble:
            self.active_bot_bubble.set_text(f"**Error:** {msg}")
        self.send_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)

    def _stop_generation(self) -> None:
        self._req_id += 1
        self.render_timer.stop()
        if self.stream_worker:
            self.stream_worker.stop()
        self.sentence_splitter = None
        self.speech.interrupt()
        self.send_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if self.active_bot_bubble and not self.active_bot_text:
            self.active_bot_bubble.set_text("_Cancelled._")

    def _reset_mic_btn(self, label: str = "Mic") -> None:
        self.mic_btn.setText(label)
        self.mic_btn.setObjectName("")
        self.mic_btn.style().unpolish(self.mic_btn)
        self.mic_btn.style().polish(self.mic_btn)

    def _toggle_mic(self) -> None:
        if self.rec_proc is not None:
            proc = self.rec_proc
            wav_path = self.rec_wav
            err_path = self.rec_err
            self.rec_proc = None
            self.rec_wav = None
            self.rec_err = None

            exited_early = proc.poll() is not None
            if not exited_early:
                proc.send_signal(signal.SIGINT)
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()

            err_text = ""
            if err_path and err_path.is_file():
                err_text = err_path.read_text(encoding="utf-8", errors="replace").strip()[-800:]
                err_path.unlink(missing_ok=True)

            wav_size = wav_path.stat().st_size if wav_path and wav_path.is_file() else 0
            if exited_early or not wav_path or wav_size <= 2048:
                if wav_path:
                    wav_path.unlink(missing_ok=True)
                self._reset_mic_btn("Mic")
                detail = err_text or f"Recorded file too small ({wav_size} bytes). Check `arecord -l` and VM Audio Input."
                QMessageBox.warning(self, "Recording Failed", detail)
                return

            cfg = self.current_cfg or load_cfg()
            wfile = cfg.get("whisper_file")
            model_path = WHISPER_DIR / wfile if wfile else None
            if not model_path or not model_path.is_file():
                wav_path.unlink(missing_ok=True)
                self._reset_mic_btn("Mic")
                QMessageBox.warning(self, "No Whisper Model", "Download a Whisper model in Models & GPU first.")
                return

            self._reset_mic_btn("STT…")
            self.whisper_worker = WhisperWorker(wav_path, model_path)
            self.whisper_worker.transcribed.connect(self._on_stt_done)
            self.whisper_worker.error_occurred.connect(self._on_stt_err)
            self.whisper_worker.start()
            return

        self.speech.interrupt()

        if pipewire_ready() and shutil.which("pw-record"):
            rec_bin = shutil.which("pw-record")
            cmd_builder = lambda path: [rec_bin, "--rate=16000", "--channels=1", "--format=s16", str(path)]
        else:
            rec_bin = shutil.which("arecord")
            if not rec_bin:
                QMessageBox.warning(self, "No Recorder", "Neither a running PipeWire server nor arecord was found.")
                return
            cmd_builder = lambda path: [rec_bin, "-f", "S16_LE", "-r", "16000", "-c", "1", "-t", "wav", str(path)]

        fd, wav_name = tempfile.mkstemp(prefix="agora-stt-", suffix=".wav")
        os.close(fd)
        efd, err_name = tempfile.mkstemp(prefix="agora-stt-", suffix=".err")
        os.close(efd)
        self.rec_wav = Path(wav_name)
        self.rec_err = Path(err_name)
        try:
            with self.rec_err.open("wb") as err_fh:
                self.rec_proc = subprocess.Popen(
                    cmd_builder(self.rec_wav),
                    shell=False,
                    stdout=subprocess.DEVNULL,
                    stderr=err_fh,
                )
        except Exception as exc:
            self.rec_wav.unlink(missing_ok=True)
            self.rec_err.unlink(missing_ok=True)
            self.rec_wav = None
            self.rec_err = None
            QMessageBox.warning(self, "Recording Failed", str(exc))
            return

        self.mic_btn.setText("Stop Rec")
        self.mic_btn.setObjectName("danger")
        self.mic_btn.style().unpolish(self.mic_btn)
        self.mic_btn.style().polish(self.mic_btn)

    def _on_stt_done(self, text: str) -> None:
        self._reset_mic_btn("Mic")
        if not text:
            return
        cur = self.input_box.text().strip()
        combined = (cur + " " + text).strip() if cur else text
        self.input_box.setText(combined)
        self.input_box.setFocus()
        if self.auto_send_chk.isChecked() and not self._is_busy():
            self._send_message()

    def _on_stt_err(self, msg: str) -> None:
        self._reset_mic_btn("Mic")
        QMessageBox.warning(self, "STT Error", msg)


def main() -> None:
    minimized = "--minimized" in sys.argv
    tray_or_toggle = "--tray-or-toggle" in sys.argv

    # Single-instance check: never spawn duplicate tray icons.
    if minimized:
        if try_signal_existing_instance("noop"):
            sys.exit(0)
    elif try_signal_existing_instance("toggle"):
        sys.exit(0)

    app = QApplication(sys.argv)
    app.setWindowIcon(make_tray_icon("#35a854"))
    app.setQuitOnLastWindowClosed(False)

    tray = QSystemTrayIcon(make_tray_icon("#e06c3a"), app)
    win = AgoraAssistantWindow(tray)

    ipc = SingleInstanceServer()
    if ipc.start():
        def handle_cmd(cmd: str) -> None:
            if cmd == "toggle":
                win.toggle_visible()
            elif cmd == "show":
                win.show()
                win.raise_()
                win.activateWindow()
            elif cmd == "hide":
                win.hide()

        ipc.command_received.connect(handle_cmd)

    app.aboutToQuit.connect(ipc.stop)
    app.aboutToQuit.connect(win.speech.shutdown)

    menu = QMenu()
    act_chat = QAction("Open Chat", menu)
    act_chat.triggered.connect(lambda: (win.tabs.setCurrentIndex(0), win.show(), win.raise_(), win.activateWindow()))
    act_cfg = QAction("Models, Voices && GPU…", menu)
    act_cfg.triggered.connect(lambda: (win.tabs.setCurrentIndex(1), win.show(), win.raise_(), win.activateWindow()))
    act_quit = QAction("Quit Assistant", menu)
    act_quit.triggered.connect(app.quit)
    menu.addAction(act_chat)
    menu.addAction(act_cfg)
    menu.addSeparator()
    menu.addAction(act_quit)
    tray.setContextMenu(menu)
    tray.setToolTip("Agora OS — Local AI Assistant")

    def on_activated(reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            win.toggle_visible()

    tray.activated.connect(on_activated)
    tray.show()

    if not minimized and not tray_or_toggle:
        win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
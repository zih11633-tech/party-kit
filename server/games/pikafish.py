"""Optional local Pikafish UCI adapter for the explicitly selected master level.

The executable and its NNUE file are operator-installed, never supplied by
a client. Each search owns a subprocess; the room engine remains authoritative.
"""
from __future__ import annotations

import os
import queue
import re
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from time import monotonic

MASTER_MOVETIME_MS = 5000
STARTUP_SECONDS = 4.0  # shared budget for uci/isready
SEARCH_GRACE_SECONDS = 2.0
POLL_SECONDS = .05
FILES = "abcdefghi"
MOVE_RE = re.compile(r"[a-i][0-9][a-i][0-9]\Z")


class EngineError(Exception):
    """External engine unavailable or returned an invalid response."""


class SearchCancelled(EngineError):
    pass


@dataclass(frozen=True)
class Config:
    executable: Path
    weights: Path | None = None

    def command(self):
        return [str(self.executable)]


def configured():
    """Return only trusted local operator configuration, not a readiness claim."""
    raw = os.environ.get("PARTY_KIT_PIKAFISH_PATH", "").strip()
    if not raw:
        return None
    try:
        binary = Path(raw).expanduser().resolve()
        raw_weights = os.environ.get("PARTY_KIT_PIKAFISH_NNUE", "").strip()
        weights = Path(raw_weights).expanduser().resolve() if raw_weights else None
        # Strings go into a line-oriented engine protocol, not a shell.
        if (not binary.is_file() or (weights is not None and not weights.is_file())
                or any(c in str(binary) for c in "\r\n\0")
                or weights is not None and any(c in str(weights) for c in "\r\n\0")):
            return None
        if os.name != "nt" and not os.access(binary, os.X_OK):
            return None
        return Config(binary, weights)
    except (OSError, ValueError, RuntimeError):
        return None


def available():
    return configured() is not None


def to_fen(board, side, quiet=0, move_count=0):
    """Xiangqi FEN: black at top, red uppercase/white-to-move ('w')."""
    ranks = []
    for row in board:
        parts = []
        empty = 0
        for piece in row:
            if not piece:
                empty += 1
                continue
            if empty:
                parts.append(str(empty))
                empty = 0
            parts.append(piece[1] if piece[0] == "r" else piece[1].lower())
        if empty:
            parts.append(str(empty))
        ranks.append("".join(parts))
    return "/".join(ranks) + f" {'w' if side == 'red' else 'b'} - - {quiet} {move_count//2+1}"


def encode_move(move):
    r,c,tr,tc = move
    return f"{FILES[c]}{9-r}{FILES[tc]}{9-tr}"


def decode_move(token):
    if not MOVE_RE.fullmatch(token):
        raise EngineError("invalid UCI move format")
    return 9-int(token[1]), FILES.index(token[0]), 9-int(token[3]), FILES.index(token[2])


def _cancelled(cancel):
    if cancel is not None and cancel.is_set():
        raise SearchCancelled("search canceled")


class UCIProcess:
    def __init__(self, config, cancel=None):
        self.config = config
        self.cancel = cancel
        self.process = None
        self.reader = None
        self.stop_reader = threading.Event()
        self.lines = queue.Queue(maxsize=256)

    def __enter__(self):
        _cancelled(self.cancel)
        try:
            self.process = subprocess.Popen(
                self.config.command(), cwd=str(self.config.executable.parent),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                if os.name == "nt" else 0,
            )
        except (OSError, ValueError) as exc:
            raise EngineError("could not launch engine") from exc
        self.reader = threading.Thread(target=self._read, daemon=True, name="pikafish-output")
        try:
            self.reader.start()
        except BaseException:
            self.close()
            raise
        return self

    def _put(self, line):
        while not self.stop_reader.is_set():
            try:
                self.lines.put(line, timeout=POLL_SECONDS)
                return
            except queue.Full:
                pass

    def _read(self):
        try:
            for line in self.process.stdout:
                if self.stop_reader.is_set():
                    break
                self._put(line.strip())
        except (OSError, ValueError):
            pass
        finally:
            self._put(None)

    def send(self, command):
        _cancelled(self.cancel)
        if self.process.poll() is not None:
            raise EngineError("engine exited")
        try:
            self.process.stdin.write(command + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise EngineError("engine pipe closed") from exc

    def wait_for(self, predicate, deadline, on_line=None):
        while True:
            _cancelled(self.cancel)
            left = deadline - monotonic()
            if left <= 0:
                raise EngineError("engine response timed out")
            try:
                line = self.lines.get(timeout=min(left, POLL_SECONDS))
            except queue.Empty:
                if self.process.poll() is not None and not self.reader.is_alive():
                    raise EngineError("engine exited without a response")
                continue
            if line is None:
                raise EngineError("engine exited without a response")
            if line.startswith("info string ERROR:"):
                raise EngineError("engine reported: " + line[:220])
            if on_line:
                on_line(line)
            if predicate(line):
                return line

    def initialize(self):
        deadline = monotonic() + STARTUP_SECONDS
        options = set()
        identities = []

        def collect(line):
            if line.startswith("id name "):
                identities.append(line[8:])
            if line.startswith("option name ") and " type " in line:
                options.add(line[12:].split(" type ", 1)[0])

        self.send("uci")
        self.wait_for(lambda line: line == "uciok", deadline, collect)
        if not any("pikafish" in name.lower() for name in identities):
            raise EngineError("configured executable did not identify as Pikafish")
        # Bound CPU/memory per room. Only send options actually advertised.
        desired = {
            "Threads": "1", "Hash": "64", "Ponder": "false", "MultiPV": "1",
            "UCI_LimitStrength": "false", "Skill Level": "20",
        }
        if self.config.weights is not None:
            if "EvalFile" not in options:
                raise EngineError("engine does not advertise EvalFile")
            desired["EvalFile"] = str(self.config.weights)
        for name, value in desired.items():
            if name in options:
                self.send(f"setoption name {name} value {value}")
        self.send("isready")
        self.wait_for(lambda line: line == "readyok", deadline)

    def close(self):
        proc = self.process
        if proc is None:
            return
        self.stop_reader.set()
        if proc.poll() is None:
            # Never wait for 'stop'/'quit' acknowledgment from an unresponsive
            # child. Each search owns this process, so termination is safe.
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=.5)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
                proc.wait(timeout=1)
        if self.reader is not None and self.reader.ident is not None:
            self.reader.join(timeout=.5)
        for stream in (proc.stdin, proc.stdout):
            if stream is not None:
                try:
                    stream.close()
                except (OSError, ValueError):
                    pass

    def __exit__(self, exc_type, exc, tb):
        self.close()


def choose_move(game, *, movetime_ms=MASTER_MOVETIME_MS, config=None):
    """Ask the engine for one move. Return only an authoritative legal move."""
    from . import xiangqi as rules

    cancel = game.get("_cancelSearch")
    _cancelled(cancel)
    config = configured() if config is None else config
    if config is None:
        raise EngineError("engine not configured")
    board, side = game["board"], game["currentSide"]
    legal = {encode_move(m): m for m in rules.legal_moves(board, side)}
    if not legal:
        return None
    fen = to_fen(board, side, game.get("quietMoves", 0), game.get("moveCount", 0))
    with UCIProcess(config, cancel) as engine:
        engine.initialize()
        engine.send("position fen " + fen)
        # Room adjudication remains independent of engine-specific repetition
        # and long-check rules. Do not send an external result/score to clients.
        engine.send(f"go movetime {movetime_ms} searchmoves " + " ".join(sorted(legal)))
        line = engine.wait_for(lambda s: s.startswith("bestmove "),
                               monotonic() + movetime_ms/1000 + SEARCH_GRACE_SECONDS)
        fields = line.split()
        if len(fields) < 2 or fields[1] not in legal:
            raise EngineError("engine returned an illegal or empty move")
        move = decode_move(fields[1])
        if move != legal[fields[1]] or not rules.legal_move(board, side, *move):
            raise EngineError("engine move failed server validation")
        _cancelled(cancel)
        return move

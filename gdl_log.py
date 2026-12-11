"""The Downloads history log: everything every run did, kept for good.

Each run (a download, checking everything, marking all as downloaded, clearing a history) is written as it
happens to a plain text file for the month it started in: "Download history/2026-12.log". Nothing is ever deleted
or rotated. Each line is "date time  text"; a run starts with a "▶ START" line and ends with a "■ END" line, so the
files read fine in Notepad and the History log window can list the runs.

Lines are written (and flushed) one at a time, so a crash or a stopped run still leaves everything up to that
moment."""
import re
import threading
import time
from pathlib import Path

import paths

START = "▶ START"
END = "■ END"
LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})  (.*)$")
_lock = threading.Lock()


def folder():
    return paths.ensure(paths.place("gdl_log"))


def month_file(t=None):
    return folder() / (time.strftime("%Y-%m", time.localtime(t)) + ".log")


def _stamp(t=None):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t))


class Session:
    """One run's part of the history log. write() is safe to call from any thread."""

    def __init__(self, title):
        self.title = title
        self.path = month_file()
        self.t0 = time.monotonic()
        self.ended = False
        self._write(f"{START}  {title}")

    def _write(self, text):
        text = str(text).replace("\r", "")
        lines = text.split("\n")
        stamp = _stamp()
        with _lock:
            try:
                with open(self.path, "a", encoding="utf-8", newline="\n") as f:
                    for ln in lines:
                        f.write(f"{stamp}  {ln}\n")
            except OSError:
                pass             # the history log must never stop a download

    def write(self, line):
        if not self.ended:
            self._write(line)

    def end(self, outcome):
        if self.ended:
            return
        took = time.monotonic() - self.t0
        m, s = divmod(int(took), 60)
        h, m = divmod(m, 60)
        dur = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
        self._write(f"{END}  {outcome} (took {dur})")
        self.ended = True


def note(title, text):
    """A one-off entry (for example: a download's history was cleared)."""
    s = Session(title)
    s.write(text)
    s.end("Done")


def logger(log, session):
    """A log function that writes to the app's log and to the history log."""
    def both(line):
        log(line)
        session.write(line)
    return both


# ----- reading it back -----
class Run:
    __slots__ = ("path", "start", "end", "title", "outcome", "when", "lines")

    def __init__(self, path, start, when, title):
        self.path, self.start, self.when, self.title = path, start, when, title
        self.end = None
        self.outcome = ""
        self.lines = 0


def files():
    """The month files, newest first."""
    return sorted(folder().glob("*.log"), reverse=True)


def runs():
    """Every run in the history log, newest first."""
    out = []
    for path in files():
        found = []
        current = None
        try:
            with open(path, "rb") as f:
                pos = 0
                for raw in f:
                    line = raw.decode("utf-8", "replace").rstrip("\n")
                    m = LINE_RE.match(line)
                    if m:
                        text = m.group(2)
                        if text.startswith(START):
                            if current is not None and current.end is None:
                                current.end = pos
                            current = Run(path, pos, m.group(1), text[len(START):].strip())
                            found.append(current)
                        elif text.startswith(END) and current is not None:
                            current.outcome = text[len(END):].strip()
                            current.end = pos + len(raw)
                            current.lines += 1
                            current = None
                            pos += len(raw)
                            continue
                    if current is not None:
                        current.lines += 1
                    pos += len(raw)
                if current is not None and current.end is None:
                    current.end = pos
                    current.outcome = current.outcome or "Didn't finish (still running, or the app was closed)"
        except OSError:
            continue
        out += reversed(found)
    return out


def text_of(run):
    """A run's lines."""
    try:
        with open(run.path, "rb") as f:
            f.seek(run.start)
            return f.read(max(0, run.end - run.start)).decode("utf-8", "replace")
    except OSError:
        return ""


def search(runs_, needle):
    """The runs whose lines contain needle (any case)."""
    needle = needle.lower()
    by_file = {}
    for r in runs_:
        by_file.setdefault(r.path, []).append(r)
    hits = set()
    for path, rs in by_file.items():
        try:
            data = Path(path).read_bytes()
        except OSError:
            continue
        for r in rs:
            if needle in data[r.start:r.end].decode("utf-8", "replace").lower():
                hits.add(id(r))
    return [r for r in runs_ if id(r) in hits]


def recorded(title, fn):
    """A job function that also writes everything it logs to the history log, with how it ended."""
    def job(*args, log, progress, **kwargs):
        import jobs
        session = Session(title)
        both = logger(log, session)
        try:
            result = fn(*args, log=both, progress=progress, **kwargs)
        except jobs.JobStopped:
            session.end("Stopped (files that finished are kept and remembered)")
            raise
        except Exception as exc:
            session.write(f"ERROR: {exc}")
            session.end("Didn't finish")
            raise
        summary = result.get("summary", "") if isinstance(result, dict) else str(result or "")
        for line in (result.get("detail") or []) if isinstance(result, dict) else []:
            session.write(line)
        me = jobs.current()
        stopped = me is not None and me.stop_requested
        session.end(("Stopped: " if stopped else "Finished: ") + (summary or "done"))
        return result
    return job

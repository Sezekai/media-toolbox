"""What you already have, from everywhere, for the Downloads tool.

A file counts as downloaded when any of these knows it:
- the download history (everything the app downloaded, and everything marked as downloaded: by Mark all, by the
  Bookmarks list, or found in your folders before),
- the download folder (by file name),
- the folders you keep downloads in ("Also skip files already in"), subfolders included (by file name).

Names are compared without their extension, any case: "GxT2a1.jpeg" in your folders counts for "GxT2a1.jpg", and a
GIF you saved as "abc.mp4" counts for "abc.gif". Very short names (under 5 characters, like "1.jpg") are too common
to mean the same file, so they don't count.

Files found in a folder but not yet in the history are added to the history when a scan meets them, so they stay
known after you move or delete them.

Listing big folders takes a while, so each folder's list is kept (Downloads/folder lists) with every subfolder's
modified time. Next time only subfolders whose time changed are read again: a subfolder's time changes when files
are added, removed or renamed in it."""
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path

import paths

SKIP_EXT = (".part", ".ini", ".db", ".json", ".txt", ".lnk", ".tmp")
MIN_STEM = 5


def stem(name):
    """A file name without its extension, lower case: what names are compared by."""
    n = os.path.basename(str(name or "")).lower()
    base, dot, ext = n.rpartition(".")
    return base if dot and base and 0 < len(ext) <= 5 else n


def stems(names):
    return {s for s in (stem(n) for n in names) if len(s) >= MIN_STEM}


def _cache_dir():
    return paths.ensure(paths.place("data") / "Downloads" / "folder lists")


def _cache_file(root):
    h = hashlib.sha1(os.path.normcase(os.path.abspath(str(root))).encode("utf-8")).hexdigest()[:16]
    return _cache_dir() / f"{h}.json"


def list_folder(root, progress=None, log=None):
    """Lower-case file names in root and its subfolders, using (and updating) the kept list."""
    root = str(root)
    if not os.path.isdir(root):
        if log:
            log(f"Skipping a folder that isn't there: {root}")
        return set()
    cf = _cache_file(root)
    try:
        old = json.loads(cf.read_text(encoding="utf-8"))
        dirs = old.get("dirs", {}) if old.get("root") == root else {}
    except (OSError, ValueError):
        dirs = {}
    new_dirs, names = {}, set()
    read = kept = 0
    stack = [root]
    t0 = time.monotonic()
    while stack:
        d = stack.pop()
        try:
            mt = os.stat(d).st_mtime_ns
        except OSError:
            continue
        rec = dirs.get(d)
        if rec and rec[0] == mt:
            files, subs = rec[1], rec[2]
            kept += 1
        else:
            files, subs = [], []
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            if e.is_dir(follow_symlinks=False):
                                subs.append(e.path)
                            elif e.is_file() and not e.name.lower().endswith(SKIP_EXT):
                                files.append(e.name.lower())
                        except OSError:
                            pass
            except OSError:
                continue
            read += 1
        new_dirs[d] = [mt, files, subs]
        names.update(files)
        stack.extend(subs)
        if progress and (read + kept) % 200 == 0:
            progress(0, 0, f"Listing {root}: {len(names):,} files so far", eta=False)
    try:
        cf.write_text(json.dumps({"root": root, "when": time.time(), "dirs": new_dirs}), encoding="utf-8")
    except OSError:
        pass
    if log:
        log(f"Listed {root}: {len(names):,} files in {len(new_dirs):,} folders ({read:,} read, {kept:,} unchanged) "
            f"in {time.monotonic() - t0:.1f} s.")
    return names


def history_keys(path):
    if not path or not Path(path).is_file():
        return set()
    try:
        con = sqlite3.connect(str(path), timeout=30)
        try:
            return {r[0] for r in con.execute("SELECT entry FROM archive")}
        finally:
            con.close()
    except sqlite3.Error:
        return set()


class Known:
    """Everything that says a file is already downloaded."""
    HISTORY, FOLDER, FOLDERS = "history", "download folder", "your folders"

    def __init__(self, history, download_folder="", folders=(), progress=None, log=None):
        import gdl_engine as ge
        self.history = history
        self.keys = history_keys(history)
        self.folder_names = stems(list_folder(download_folder, progress, log)) if download_folder else set()
        self.other_names = set()
        for f in folders:
            self.other_names |= stems(list_folder(f, progress, log))
        self._entry = ge.twitter_entry

    def where(self, name, tweet=None, num=None, key=None):
        """Where it's known from (HISTORY, FOLDER or FOLDERS), or None when it isn't."""
        if key is None and tweet:
            key = self._entry(tweet, num or "1")
        if key and key in self.keys:
            return self.HISTORY
        n = stem(name)
        if len(n) >= MIN_STEM and n in self.folder_names:
            return self.FOLDER
        if len(n) >= MIN_STEM and n in self.other_names:
            return self.FOLDERS
        return None

    def remember(self, keys):
        """Add to the history (and to what's known now)."""
        import gdl_engine as ge
        keys = [k for k in keys if k and k not in self.keys]
        if keys and self.history:
            ge.history_add(self.history, keys)
            self.keys.update(keys)
        return len(keys)

    def forget(self, keys):
        """Take out of the history (files found in your folders still count)."""
        keys = [k for k in keys if k]
        if not keys or not self.history or not Path(self.history).is_file():
            return 0
        con = sqlite3.connect(str(self.history), timeout=30)
        try:
            with con:
                con.executemany("DELETE FROM archive WHERE entry = ?", [(k,) for k in keys])
        finally:
            con.close()
        self.keys.difference_update(keys)
        return len(keys)

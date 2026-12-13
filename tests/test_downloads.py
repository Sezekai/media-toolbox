"""The Downloads tool: where bookmark runs stop, the commands built for gallery-dl, history, the store, and
reading which Twitter account Firefox is signed in to. With gallery-dl installed (and not on Windows, where a
wrapper script can't stand in for the .exe) a full scan-then-download runs against a fake bookmarks site."""
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import browser_account as ba
import gdl_engine as ge
import gdl_store as gs
import settings


def L(kind, tweet, name=None, num="1"):
    return ge.Line(kind, name or f"f{tweet}_{num}.jpg", str(tweet), num, "twitter", "a")


def test_a_long_list_of_files_goes_in_a_settings_file(places, tmp_path):
    src = {"kind": "bookmarks", "urls": [gs.BOOKMARKS_URL], "options": {"folder": "D:/x", "videos": False}}
    ids = ", ".join(str(1800000000000000000 + i) for i in range(16262))
    cmd = ge.build_command("gallery-dl.exe", src, "h.sqlite3", "download", str(tmp_path), keep_filter=f"tweet_id in {{{ids}}}")
    assert "--filter" not in cmd
    import json
    conf = json.loads(Path(cmd[cmd.index("-c") + 1]).read_text(encoding="utf-8"))
    assert "1800000000000016261" in conf["file-filter"] and "'photo'" in conf["file-filter"]
    assert len(subprocess.list2cmdline(cmd)) < 4000     # far under Windows' 32,767


def test_command_for_a_bookmarks_scan(places):
    src = {"kind": "bookmarks", "urls": [gs.BOOKMARKS_URL],
           "options": {"folder": "C:/dl/new", "login": "browser", "browser": "firefox", "naming": "original"}}
    cmd = ge.build_command("gallery-dl.exe", src, "h.sqlite3", "scan", "tmp")
    assert cmd[-1] == gs.BOOKMARKS_URL
    assert ["-D", "C:/dl/new"] == cmd[cmd.index("-D"):cmd.index("-D") + 2]
    assert "--no-download" in cmd and "--cookies-from-browser" in cmd
    assert f"archive-format={ge.TWITTER_KEY}" in cmd and "archive-event=none" in cmd
    assert any(c.startswith("prepare-after:" + ge.MARK) for c in cmd)


def test_command_download_keeps_just_the_new_files(places):
    src = {"kind": "recent", "urls": ["https://x.com/artist/media"],
           "options": {"folder": "D:/x", "videos": False, "first": 10}}
    cmd = ge.build_command("gallery-dl.exe", src, "h.sqlite3", "download", "tmp", keep_filter="tweet_id in {1, 2}")
    f = cmd[cmd.index("--filter") + 1]
    assert "tweet_id in {1, 2}" in f and "'photo'" in f and "'video'" not in f
    assert "archive-event=file,skip" in cmd and "--no-download" not in cmd
    assert "-A" not in cmd  # the filter decides; stopping early could miss some
    shown = ge.show_command(src)
    assert "output.mode" not in shown and "--range" in shown


def test_parse_mark():
    line = ge.parse_mark(f"{ge.MARK}N\tabc.jpg\t123\t2\ttwitter\tSomeone")
    assert (line.kind, line.name, line.tweet, line.num, line.key) == ("N", "abc.jpg", "123", "2", "twitter123_2")
    assert ge.parse_mark("D:/x/abc.jpg") is None
    other = ge.parse_mark(f"{ge.MARK}N\tpic.png\tNone\t1\tpixiv\tNone")
    assert other.tweet == "" and other.key is None and other.author == ""


def test_history_add_and_count(places, tmp_path):
    h = tmp_path / "h.sqlite3"
    assert ge.history_count(h) == 0
    ge.history_add(h, ["twitter1_1", "twitter2_1", "twitter1_1"])
    assert ge.history_count(h) == 2
    con = sqlite3.connect(h)  # gallery-dl's own archive layout
    assert con.execute("SELECT entry FROM archive ORDER BY entry").fetchall() == [("twitter1_1",), ("twitter2_1",)]
    con.close()


def test_store_round_trip(places):
    data = gs.load()
    assert [data["accounts"][k]["name"] for k, _n in gs.ACCOUNTS] == ["Main account", "Second account"]
    assert gs.history_file(data["accounts"]["main"]) == gs.history_file(data["accounts"]["second"])
    src = gs.new_download(["https://x.com/a/media"], {"folder": "D:/a"})
    gs.put(src)
    assert gs.load()["recent"][0]["id"] == src["id"]
    src["kind"], src["name"] = "saved", "Artist A"
    gs.put(src)
    data = gs.load()
    assert not data["recent"] and data["saved"][0]["name"] == "Artist A"
    assert gs.history_file(src) != gs.history_file(data["accounts"]["main"])
    twin = gs.new_download(["https://x.com/a/media"], {"folder": "D:/a"})
    assert gs.same_setup(src, twin)


def test_seeds_only_from_a_chosen_folder(tmp_path):
    assert gs.seeds_from_folder("") == []
    (tmp_path / "a.jpg").write_text("x")
    (tmp_path / "desktop.ini").write_text("x")
    assert gs.seeds_from_folder(str(tmp_path)) == ["a.jpg"]


def test_firefox_account(tmp_path, monkeypatch):
    prof = tmp_path / "Profiles" / "abc.default-release"
    prof.mkdir(parents=True)
    (tmp_path / "profiles.ini").write_text("[Profile0]\nName=default-release\nIsRelative=1\n"
                                           "Path=Profiles/abc.default-release\nDefault=1\n")
    con = sqlite3.connect(prof / "cookies.sqlite")
    con.execute("CREATE TABLE moz_cookies (name TEXT, value TEXT, host TEXT, lastAccessed INTEGER)")
    con.execute("INSERT INTO moz_cookies VALUES ('twid', 'u%3D1234567890', '.x.com', 5)")
    con.commit()
    con.close()
    monkeypatch.setattr(ba, "firefox_dir", lambda: tmp_path)
    assert ba.twitter_user_id() == "1234567890"


# ----- a whole run against a fake bookmarks site -----
FAKE = '''
from gallery_dl.extractor.common import Extractor, Message
import os
class FaketwExtractor(Extractor):
    category = "twitter"
    subcategory = "bookmark"
    pattern = r"https://x\\.com/i/bookmarks"
    archive_fmt = "{tweet_id}_{retweet_id}_{num}"
    filename_fmt = "{filename}.{extension}"
    directory_fmt = ("twitter",)
    def items(self):
        base = os.environ["FAKE_BASE"]
        for item in open(os.environ["FAKE_TW"]).read().split():
            tid, num, name = item.split(":")
            stem, ext = name.rsplit(".", 1)
            kw = {"tweet_id": int(tid), "retweet_id": 0, "num": int(num), "filename": stem, "extension": ext,
                  "type": "photo", "author": {"name": "a"}}
            yield Message.Directory, "", kw
            yield Message.Url, base + name, kw
'''


class _Events:
    def started(self, name):
        pass

    def finished(self, path):
        pass

    def status(self, text):
        pass


def _fake_site(tmp_path, monkeypatch):
    """A fake bookmarks page served locally, read by the real gallery-dl through a wrapper script."""
    pytest.importorskip("gallery_dl")
    www, mods, dl = tmp_path / "www", tmp_path / "mods", tmp_path / "dl"
    for d in (www, mods, dl):
        d.mkdir(parents=True, exist_ok=True)
    (mods / "faketw.py").write_text(FAKE)
    (tmp_path / "conf.json").write_text('{"extractor": {"module-sources": ["%s"]}}' % mods)
    wrapper = tmp_path / "gdl"
    wrapper.write_text(f"#!/bin/sh\nexec {sys.executable} -m gallery_dl -c {tmp_path / 'conf.json'} \"$@\"\n")
    wrapper.chmod(0o755)
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(www)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("FAKE_BASE", f"http://127.0.0.1:{server.server_port}/")
    monkeypatch.setenv("FAKE_TW", str(tmp_path / "tw.txt"))
    settings.save({"gdl_exe": str(wrapper)})

    def bookmarks(tweets):
        items = [f"{t}:1:f{t}_1.jpg" for t in tweets]
        for it in items:
            (www / it.split(":")[2]).write_text("x")
        (tmp_path / "tw.txt").write_text(" ".join(items))
    return dl, bookmarks, server


@pytest.mark.skipif(sys.platform == "win32", reason="needs a wrapper script in place of gallery-dl.exe")
def test_bookmarks_run_end_to_end(places, tmp_path, monkeypatch):
    dl, bookmarks, server = _fake_site(tmp_path, monkeypatch)
    src = {"id": "main", "kind": "bookmarks", "urls": [gs.BOOKMARKS_URL],
           "options": {"folder": str(dl), "stop_after": 6}}
    hist = gs.history_file(src)
    # newest first: new ones; a few older tweets you already have, bookmarked together; more new ones (an
    # earlier version stopped at the old ones and missed these); what the last run downloaded; years of older
    # bookmarks, never reached
    old_set, last_run = [150, 149, 148, 147], list(range(140, 130, -1))
    ge.history_add(hist, [ge.twitter_entry(t, 1) for t in old_set + last_run])
    (dl / "f190_1.jpg").write_text("kept")          # already in the download folder: remembered, not downloaded
    try:
        bookmarks(list(range(200, 189, -1)) + old_set + list(range(189, 184, -1)) + last_run + list(range(130, 99, -1)))
        import gdl_log
        session = gdl_log.Session("Downloading Bookmarks (main)")
        lines = []
        log = gdl_log.logger(lines.append, session)
        rep = ge.run(src, hist, {"bookmarks": True}, log, lambda *a, **k: None, _Events())
        session.end("Finished")
        assert sorted(Path(p).name for p in rep.done) == sorted(
            [f"f{t}_1.jpg" for t in list(range(200, 190, -1)) + list(range(189, 184, -1))])
        assert "6 tweets in a row" in rep.stop_reason
        assert rep.looked < 11 + 4 + 5 + 10 + 2        # stopped inside the last run's block, not in the old years
        assert ge.twitter_entry(190, 1) in __import__("gdl_known").history_keys(hist)   # the folder file: remembered
        text = "\n".join(lines)
        assert "Scan · new: f200_1.jpg (tweet 200, @a)" in text and "Scan · already downloaded: f150_1.jpg" in text
        assert "Scan · already in download folder: f190_1.jpg" in text and "Scan · stopping:" in text
        assert text.count("Download · starting:") == 15 and text.count("Download · saved:") == 15
        assert "gallery-dl: /" not in text
        runs = gdl_log.runs()
        assert len(runs) == 1 and gdl_log.search(runs, "F186_1.JPG") == runs
        # next time: nothing new, and the files sorted away are still known
        for f in dl.iterdir():
            f.unlink()
        bookmarks([205] + list(range(200, 189, -1)) + old_set + list(range(189, 184, -1)) + last_run)
        rep = ge.run(src, hist, {"bookmarks": True}, print, lambda *a, **k: None, _Events())
        assert [Path(p).name for p in rep.done] == ["f205_1.jpg"]
    finally:
        server.shutdown()


def test_folder_lists_are_kept_and_only_changed_folders_read(tmp_path, monkeypatch):
    import gdl_known as gk
    root = tmp_path / "art"
    (root / "a" / "b").mkdir(parents=True)
    (root / "x.jpg").write_text("1")
    (root / "a" / "y.PNG").write_text("1")
    (root / "a" / "b" / "z.mp4").write_text("1")
    (root / "a" / "notes.txt").write_text("1")
    logs = []
    assert gk.list_folder(root, log=logs.append) == {"x.jpg", "y.png", "z.mp4"}
    assert "3 read" in logs[-1]
    assert gk.list_folder(root, log=logs.append) == {"x.jpg", "y.png", "z.mp4"}
    assert "0 read, 3 unchanged" in logs[-1]
    import os
    import time
    (root / "a" / "b" / "new.jpg").write_text("1")
    os.utime(root / "a" / "b", ns=(time.time_ns() + 10**9, time.time_ns() + 10**9))
    assert "new.jpg" in gk.list_folder(root, log=logs.append) and "1 read, 2 unchanged" in logs[-1]


def test_known_from_everywhere(tmp_path):
    import gdl_known as gk
    hist = tmp_path / "h.sqlite3"
    ge.history_add(hist, [ge.twitter_entry(1, 1)])
    (tmp_path / "dl").mkdir()
    (tmp_path / "dl" / "media2_1.jpg").write_text("1")
    (tmp_path / "sorted").mkdir()
    (tmp_path / "sorted" / "MEDIA3_1.JPG").write_text("1")
    k = gk.Known(hist, tmp_path / "dl", [tmp_path / "sorted"])
    assert k.where("media1_1.jpg", "1", "1") == "history"
    assert k.where("media2_1.jpg", "2", "1") == "download folder"
    assert k.where("media3_1.jpg", "3", "1") == "your folders"
    assert k.where("media4_1.jpg", "4", "1") is None
    # any extension, any case: a .jpeg for a .jpg, an .mp4 for a .gif
    (tmp_path / "sorted" / "GxT2a1Abc.jpeg").write_text("1")
    (tmp_path / "sorted" / "gifname77.MP4").write_text("1")
    (tmp_path / "sorted" / "1.jpeg").write_text("1")
    k = gk.Known(hist, tmp_path / "dl", [tmp_path / "sorted"])
    assert k.where("GxT2a1Abc.jpg", "5", "1") == "your folders"
    assert k.where("gifname77.gif", "6", "1") == "your folders"
    assert k.where("media2_1.png", "2", "1") == "download folder"
    assert k.where("1.jpg", "7", "1") is None               # too short to mean the same file
    k.remember([ge.twitter_entry(4, 1)])
    assert gk.Known(hist).where("media4_1.jpg", "4", "1") == "history"
    k.forget([ge.twitter_entry(4, 1)])
    assert gk.Known(hist).where("media4_1.jpg", "4", "1") is None


@pytest.mark.skipif(sys.platform == "win32", reason="needs a wrapper script in place of gallery-dl.exe")
def test_check_everything_with_many_new_files(places, tmp_path, monkeypatch):
    dl, _bookmarks, server = _fake_site(tmp_path, monkeypatch)
    www = tmp_path / "www"
    sorted_ = tmp_path / "sorted" / "art"
    sorted_.mkdir(parents=True)
    monkeypatch.setattr(ge, "FILTER_INLINE", 100)     # make even this list go through the settings file
    tweets = range(1800000000000000500, 1800000000000000000, -1)          # 500 bookmarks
    items = [f"{t}:1:f{t}_1.jpg" for t in tweets]
    for it in items:
        (www / it.split(":")[2]).write_text("x")
    (tmp_path / "tw.txt").write_text(" ".join(items))
    for t in list(tweets)[50:]:          # downloaded before the app and sorted away: 450 of them
        (sorted_ / f"f{t}_1.jpg").write_text("old")
    asked = []

    def confirm(count, full, has_folders, can_check):
        asked.append((count, full, has_folders))
        return ("folders", [str(sorted_.parent)])

    src = {"id": "main", "kind": "bookmarks", "urls": [gs.BOOKMARKS_URL], "options": {"folder": str(dl)}}
    lines = []
    try:
        rep = ge.run(src, gs.history_file(src), {"bookmarks": True, "full": True, "confirm": confirm}, lines.append,
                     lambda *a, **k: None, _Events())
    finally:
        server.shutdown()
    assert asked == [(500, True, False)]                 # asked once: 50 left after checking the folders
    assert rep.have == 450 and len(rep.done) == 50
    assert sorted(p.name for p in dl.iterdir()) == sorted(f"f{t}_1.jpg" for t in list(tweets)[:50])
    text = "\n".join(lines)
    assert "450 of the new files are already in those folders" in text and "-c " in text


def test_started_programs_unpack_for_themselves():
    import procenv
    env = procenv.clean({"PATH": "x", "_PYI_ARCHIVE_FILE": "a", "_PYI_APPLICATION_HOME_DIR": "b", "_MEIPASS2": "c"})
    assert env == {"PATH": "x", "PYINSTALLER_RESET_ENVIRONMENT": "1"}

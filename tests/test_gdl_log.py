"""The Downloads history log: kept for good, a file per month, read back run by run."""
import time

import gdl_log
import jobs


def test_runs_are_written_and_read_back_newest_first():
    a = gdl_log.Session("Downloading Saved one")
    a.write("Scan · new: a.jpg")
    a.write("two\nlines")
    a.end("Finished: 1 new file downloaded")
    gdl_log.note("Cleared the history of Saved one", "3 files were remembered.")
    b = gdl_log.Session("Downloading Saved two")
    b.write("Download · saved: /x/b.jpg")     # never ended: the app was closed
    runs = gdl_log.runs()
    assert [r.title for r in runs] == ["Downloading Saved two", "Cleared the history of Saved one",
                                       "Downloading Saved one"]
    assert runs[0].outcome.startswith("Didn't finish")
    assert runs[2].outcome.startswith("Finished: 1 new file downloaded (took")
    body = gdl_log.text_of(runs[2])
    assert "Scan · new: a.jpg" in body and body.count("  lines") == 1 and "Saved two" not in body
    assert gdl_log.search(runs, "B.JPG") == [runs[0]]
    assert gdl_log.month_file().name == time.strftime("%Y-%m") + ".log"


def test_recorded_jobs_say_how_they_ended():
    seen = []

    def ok(log, progress):
        log("working")
        return {"summary": "2 new files downloaded", "detail": ["Bookmarks: 2 new files"]}

    def broken(log, progress):
        log("about to fail")
        raise RuntimeError("the site said no")

    def stopped(log, progress):
        raise jobs.JobStopped()

    gdl_log.recorded("Run ok", ok)(log=seen.append, progress=None)
    for fn, name in ((broken, "Run broken"), (stopped, "Run stopped")):
        try:
            gdl_log.recorded(name, fn)(log=seen.append, progress=None)
        except (RuntimeError, jobs.JobStopped):
            pass
    by = {r.title: r for r in gdl_log.runs()}
    assert by["Run ok"].outcome.startswith("Finished: 2 new files downloaded")
    assert "Bookmarks: 2 new files" in gdl_log.text_of(by["Run ok"])
    assert by["Run broken"].outcome.startswith("Didn't finish")
    assert "ERROR: the site said no" in gdl_log.text_of(by["Run broken"])
    assert by["Run stopped"].outcome.startswith("Stopped")
    assert seen == ["working", "about to fail"]

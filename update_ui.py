"""Updates from inside the app, with the kit's updater (app_updater.py; app-standards/updates/UPDATES.md).

- A few seconds after start-up, then twice a day while it runs: ask GitHub for the newest release. When there's a
  newer one: a message at the top, a chip in the status bar, and Settings > Updates says so.
- Update: shows the version, size and what's new, then downloads as a job (bar, percentage, MB of MB, speed, time
  elapsed and left, Stop). The download is checked (size, GitHub's SHA-256, every file, app-info.json).
- Then "Restart now" (running jobs are stopped the normal way, the app quits normally, apply-update.ps1 from the new
  version swaps the App folder and opens it again) or "When I quit" (the swap happens when you close the app).
- On the next start: "Updated to X". A minute after start-up the old program folder is tidied away, and if the
  last update failed, the script's message is shown.

Settings and data live outside the App folder (paths.py), so an update never touches them."""
import os
import sys

from PySide6.QtCore import QTimer

import dialogs
import fileops
import jobs
import settings
from app_updater import Cancelled, Config, Updater
from version import __version__

REPO = "Sezekai/media-toolbox"
TWICE_A_DAY = 12 * 3600 * 1000
_banner = None
_state = {"release": None, "ready": None, "on_quit": False, "app": None}
_updater = None


def updater(log=None):
    global _updater
    if _updater is None:
        _updater = Updater(Config(app_name="Media Toolbox", repo=REPO, current=__version__,
                                  log=log or (lambda m: None), api=os.environ.get("MEDIATOOLBOX_UPDATE_API", "")))
    if log is not None:
        _updater.cfg.log = log
    return _updater


def size_text(r):
    return fileops.human_size(r.size) if r and r.size else "size not known"


# ----- start-up -----
def start(app):
    """Called once the window is up."""
    _state["app"] = app
    s = settings.load()
    last = s.get("lastVersion")
    if last and last != __version__:
        from app_updater import newer
        if newer(__version__, last):
            QTimer.singleShot(1500, lambda: app.toast(f"Updated to {__version__}.", "ok", 6))
            app.log(f"Updated from {last} to {__version__}.")
    if last != __version__:
        settings.save({"lastVersion": __version__})
    QTimer.singleShot(60 * 1000, lambda: _finish(app))       # tidy up a minute later (the script may still need App.old)
    if settings.load().get("check_updates", True):
        QTimer.singleShot(5000, lambda: check(app, quiet=True))
    timer = QTimer(app)
    timer.setInterval(TWICE_A_DAY)
    timer.timeout.connect(lambda: settings.load().get("check_updates", True) and check(app, quiet=True))
    timer.start()
    app._update_timer = timer


def _finish(app):
    try:
        res = updater(app.log).finish_on_start()
    except Exception as exc:
        app.log(f"Tidying up after an update didn't finish: {exc}")
        return
    if res and not res[0]:
        dialogs.error("The last update didn't go in", res[1] or "The update script stopped. See update.log beside "
                      "the App folder.")


# ----- checking -----
def check(app, quiet=False):
    """Look for a newer version. quiet: only speak up when there is one."""
    if updater(app.log).cfg.current == "dev" or not frozen():
        if not quiet:
            dialogs.info("Running from source", "This copy runs from the source code, so update it with git pull.",
                         icon_name="info")
        return

    def work(log, progress):
        progress(0, 0, "Asking GitHub for the newest version", eta=False)
        return {"summary": "", "release": updater(log).check()}

    app.start(jobs.Job("Checking for updates", work, short="Updates", done=lambda job: _checked(app, job, quiet),
                       failed=lambda job: None if quiet else dialogs.error(
                           "Couldn't check for updates", f"GitHub couldn't be reached: {job.error}")))


def _checked(app, job, quiet):
    if job.finished != "done" or not isinstance(job.result, dict):
        return
    r = job.result["release"]
    settings.save({"last_update_check": __import__("time").time()})
    _state["release"] = r if r.newer else None
    page = app.pages.get("settings")
    if page is not None and hasattr(page, "show_update"):
        page.show_update(r)
    _show_chip(app)
    if not r.newer:
        if not quiet:
            app.toast(f"You have the newest version, {__version__}.", "ok")
        return
    if quiet:
        _show_banner(app, r)
    else:
        offer(app, r)


def _show_banner(app, r):
    global _banner
    from widgets import Banner
    if _banner is not None:
        _banner.hide()
    if updater().cant_update():
        _banner = Banner(f"Media Toolbox {r.version} is available.",
                         f"You have {__version__}. This copy has to be updated by hand once: replace the App folder "
                         "with the one in the release zip.", "Open the download page\u2026", lambda: _open_page(r),
                         "info")
    else:
        _banner = Banner(f"Media Toolbox {r.version} is available.",
                         f"You have {__version__}. It downloads ({size_text(r)}) and replaces the program; your "
                         "settings and files stay as they are.", "Update\u2026", lambda: offer(app, r), "info")
    app.add_banner(_banner)


def _open_page(r):
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    QDesktopServices.openUrl(QUrl(r.page or f"https://github.com/{REPO}/releases/latest"))


def _show_chip(app):
    bar = getattr(app, "status", None)
    if bar is None or not hasattr(bar, "update_chip"):
        return
    if _state["ready"]:
        bar.update_chip(f"Restart to update to {_state['ready']}", lambda: _ask_restart(app))
    elif _state["release"]:
        bar.update_chip(f"Update: {_state['release'].version}", lambda: offer(app, _state["release"]))
    else:
        bar.update_chip(None, None)


# ----- downloading -----
def offer(app, r=None):
    r = r or _state["release"]
    if r is None:
        check(app)
        return
    why = updater(app.log).cant_update()
    if why:
        if dialogs.ask("This copy can't update itself", why + " Close Media Toolbox, then replace the App folder with "
                       "the one in the release zip. After that, Update does it all.", "Open the download page",
                       icon_name="info"):
            _open_page(r)
        return
    if _state["ready"] == r.version:
        _ask_restart(app)
        return
    notes = [ln for ln in r.notes.splitlines() if ln.strip()][:12]
    if not dialogs.ask(f"Update to Media Toolbox {r.version}?",
                       f"{r.asset} ({size_text(r)}) downloads from GitHub and is checked, then replaces the program "
                       f"in {updater().app_folder}. Your settings, models and files stay as they are.",
                       f"Download {size_text(r)}", note="\n".join(notes) if notes else None, icon_name="info"):
        return

    def work(log, progress):
        u = updater(log)
        me = jobs.current()
        text = f"Downloading Media Toolbox {r.version}"
        progress(0, r.size, text, size=True)
        u.download(r, progress=lambda got, total: progress(got, total or r.size, text, size=True),
                   cancelled=lambda: bool(me and me.stop_requested))
        progress(r.size, r.size, "Checked", size=True)
        return {"summary": f"Media Toolbox {r.version} downloaded and checked", "version": r.version}

    def failed(job):
        if isinstance(job.error, (Cancelled, jobs.JobStopped)):
            app.log("The update download was stopped. Nothing was changed.")
            return
        dialogs.error("Couldn't update", str(job.error))

    app.start(jobs.Job(f"Downloading Media Toolbox {r.version}", work, short="Updating",
                       done=lambda job: _downloaded(app, job), failed=failed))


def _downloaded(app, job):
    if job.finished != "done" or not isinstance(job.result, dict):
        return
    _state["ready"] = job.result["version"]
    if _banner is not None:
        _banner.hide()
    _show_chip(app)
    _ask_restart(app)


def _ask_restart(app):
    v = _state["ready"]
    if not v:
        return
    answer = dialogs.choose(f"Media Toolbox {v} is ready", "It goes in when the app closes: now, or when you quit "
                            "it yourself. The app opens again by itself after Restart now.",
                            [("later", "When I quit", "secondary"), ("now", "Restart now", "primary")])
    if answer == "now":
        restart_now(app)
    elif answer == "later":
        _state["on_quit"] = True
        app.toast(f"Media Toolbox {v} goes in when you close the app.", "ok")


def restart_now(app):
    """Stop running jobs the normal way, start the swap, and quit normally."""
    if app.queue.busy():
        if not dialogs.ask("Stop the running job and restart?", f"{app.queue.current.title} is still running. "
                           "Work finished so far is kept.", "Stop and restart", kind="danger"):
            return
    # Quit only once the install has started (UPDATES.md). If it can't start, say why and stay open: the
    # running job carries on, and the update stays ready to try again.
    try:
        updater(app.log).install(restart=True)
    except Exception as exc:  # UpdateError, or an OSError if PowerShell or the script can't be started
        msg = str(exc) or exc.__class__.__name__
        app.log(f"The update couldn't start: {msg}")
        dialogs.error("Couldn't update", f"{msg}\n\nMedia Toolbox stays open, and the update is still ready: "
                      "try Restart now again, or choose When I quit.")
        return
    _state["ready"] = None
    _state["on_quit"] = False
    app.quit_properly()


def on_quit(app):
    """Called while the app closes: if an update is waiting for "When I quit", start the swap (no restart)."""
    if _state["on_quit"] and _state["ready"]:
        try:
            updater(app.log).install(restart=False)
        except Exception as exc:  # UpdateError, or an OSError if PowerShell or the script can't be started
            app.log(f"The update couldn't start: {str(exc) or exc.__class__.__name__}")


# ----- the CI test hooks (UPDATES.md, rule 6) -----
def selftest_update():
    """--selftest-update: pretend to be an old version, update from MEDIATOOLBOX_UPDATE_API, restart into
    --selftest-update-done. Exit 0, or 2 (check), 3 (download), 4 (install)."""
    import paths
    log_lines = []

    def log(m):
        log_lines.append(m)
        try:
            os.makedirs(paths.logs_dir(), exist_ok=True)
            with open(os.path.join(paths.logs_dir(), "update-selftest.log"), "a", encoding="utf-8") as f:
                f.write(m + "\n")
        except OSError:
            pass
    pretend = os.environ.get("MEDIATOOLBOX_PRETEND_VERSION", "0.0.1")
    u = Updater(Config(app_name="Media Toolbox", repo=REPO, current=pretend, log=log,
                       api=os.environ.get("MEDIATOOLBOX_UPDATE_API", "")))
    try:
        r = u.check()
        if not r.newer:
            log(f"No newer version than {pretend}.")
            return 2
    except Exception as exc:
        log(f"Check failed: {exc}")
        return 2
    try:
        u.download(r)
    except Exception as exc:
        log(f"Download failed: {exc}")
        return 3
    try:
        u.install(restart=True, restart_args="--selftest-update-done")
    except Exception as exc:
        log(f"Install failed: {exc}")
        return 4
    return 0


def selftest_update_done():
    """--selftest-update-done: the new copy says it started."""
    import paths
    try:
        folder = paths.logs_dir()
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "update-selftest.txt"), "w", encoding="utf-8") as f:
            f.write(f"UPDATED {__version__}\n")
    except OSError:
        return 1
    return 0


def frozen():
    return bool(getattr(sys, "frozen", False))

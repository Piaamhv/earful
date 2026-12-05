"""Control of the episode being recorded right now: cancelling it at any moment (even in the middle
of a slow voice) and showing what a slow voice is doing, so a job never looks frozen.

Only one episode is recorded at a time, so one shared switch is enough."""
from __future__ import annotations

import threading


class Cancelled(Exception):
    pass


_cancel = threading.Event()
_status_hook = None  # set by the running job: shows a message on its card
_job_thread = None   # only the episode's own thread is affected (voice previews are not)


def start(status_hook=None) -> None:
    global _status_hook, _job_thread
    _cancel.clear()
    _status_hook = status_hook
    _job_thread = threading.get_ident()


def finish() -> None:
    global _status_hook, _job_thread
    _cancel.clear()
    _status_hook = None
    _job_thread = None


def cancel() -> None:
    _cancel.set()


def _mine() -> bool:
    return _job_thread is not None and threading.get_ident() == _job_thread


def cancelled() -> bool:
    return _mine() and _cancel.is_set()


def check() -> None:
    if cancelled():
        raise Cancelled()


def wait(seconds: float) -> None:
    """Sleep, but wake up and stop at once if the episode is cancelled."""
    if not _mine():
        import time
        time.sleep(seconds)
        return
    if _cancel.wait(seconds):
        raise Cancelled()


def status(message: str) -> None:
    """Say what a slow step is doing (e.g. 'Gemini is busy, retrying in 20 s')."""
    hook = _status_hook if _mine() else None
    if hook:
        try:
            hook(message)
        except Exception:
            pass

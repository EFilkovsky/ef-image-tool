"""Start EF Image Tool.

This is what the exe runs. It first tries to hand the files to a copy that is already open, using only
the standard library, and loads Qt and the image codecs only when this copy will show the window.
"""
from __future__ import annotations

import multiprocessing
import os
import sys


def run():
    multiprocessing.freeze_support()   # required before anything else in a PyInstaller build
    args = sys.argv[1:]
    if args[:1] == ["--selftest"]:
        import main
        sys.exit(main.selftest(args[1:]))
    paths = [os.path.abspath(a) for a in args if not a.startswith("-")]

    import instance
    try:
        state, primary = instance.hand_off_or_become_primary(paths)
    except OSError:
        state, primary = "alone", None  # no app-data folder or pipe: run without hand-off
    if state == "handed_off":
        sys.exit(0)
    import main
    main.main(paths, primary)


if __name__ == "__main__":
    run()

import multiprocessing
import os
import sys

from muqdj.core.logging_util import ensure_stdio


def _run():
    multiprocessing.freeze_support()
    ensure_stdio()
    os.environ["MUQDJ_NO_DJ"] = "1"
    from muqdj.player_app.main import main

    return main(dj_enabled=False)


if __name__ == "__main__":
    sys.exit(_run())

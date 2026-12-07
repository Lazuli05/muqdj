import multiprocessing
import sys

from muqdj.core.logging_util import ensure_stdio


def _run():
    multiprocessing.freeze_support()
    ensure_stdio()
    from muqdj.encoder_app.main import main

    return main()


if __name__ == "__main__":
    sys.exit(_run())

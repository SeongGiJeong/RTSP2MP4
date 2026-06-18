"""Application entry point."""

import logging
import sys
import threading

from PyQt6.QtWidgets import QApplication

from .app import MainWindow

logging.basicConfig(level=logging.WARNING)
log = logging.getLogger(__name__)


def _thread_excepthook(args: threading.ExceptHookArgs) -> None:
    if args.exc_value is not None:
        log.error(
            "uncaught thread %s",
            args.thread.name if args.thread else "?",
            exc_info=(
                args.exc_type,
                args.exc_value,
                args.exc_traceback,
            ),
        )


def main() -> int:
    threading.excepthook = _thread_excepthook
    app = QApplication(sys.argv)
    app.setApplicationName("RTSP2MP4")
    window = MainWindow()
    window.prepare_first_show()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

"""Shows the pipeline's warnings on the page of the GitHub Actions run.

A warning does not stop the pipeline, so the run stays green and the warning is only in
the full log, which GitHub hides from visitors who are not signed in. A line that starts
with '::warning' makes GitHub list the message under Annotations, on the run's own page.
"""

from __future__ import annotations

import logging
import os

# 'python -m realestate.pipeline' runs the pipeline under the name '__main__'
OWN_LOGGERS = ("__main__", "realestate")


class AnnotationHandler(logging.Handler):
    """Prints each warning or error of the pipeline as a GitHub annotation."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)

    def filter(self, record: logging.LogRecord) -> bool:
        # The libraries' own warnings stay in the log only
        return record.name.split(".")[0] in OWN_LOGGERS and bool(super().filter(record))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            kind = "error" if record.levelno >= logging.ERROR else "warning"
            # A command is one line, so GitHub asks for these three characters escaped
            text = record.getMessage().replace("%", "%25")
            text = text.replace("\r", "%0D").replace("\n", "%0A")
            print(f"::{kind} title=Data pipeline::{text}", flush=True)
        except Exception:
            self.handleError(record)


def show_warnings_on_run_page() -> None:
    """Adds the annotations when running on GitHub Actions. Does nothing elsewhere."""
    root = logging.getLogger()
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    if not any(isinstance(handler, AnnotationHandler) for handler in root.handlers):
        root.addHandler(AnnotationHandler())

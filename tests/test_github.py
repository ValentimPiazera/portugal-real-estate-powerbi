import logging

import pytest

from realestate.github import AnnotationHandler, show_warnings_on_run_page


@pytest.fixture(autouse=True)
def _restore_root_logger():
    root = logging.getLogger()
    before = list(root.handlers)
    yield
    root.handlers[:] = before


def test_warning_becomes_an_annotation(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    show_warnings_on_run_page()
    # The name of the logger in 'python -m realestate.pipeline'
    logging.getLogger("__main__").warning("Keeping the last INE values: %s", "timed out")
    expected = "::warning title=Data pipeline::Keeping the last INE values: timed out\n"
    assert capsys.readouterr().out == expected


def test_message_stays_on_one_line(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    show_warnings_on_run_page()
    logging.getLogger("realestate.ine").error("10% lower\r\nthan before")
    assert capsys.readouterr().out == (
        "::error title=Data pipeline::10%25 lower%0D%0Athan before\n"
    )


def test_info_and_libraries_are_left_out(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    show_warnings_on_run_page()
    logging.getLogger("realestate.pipeline").info("Final status: updated")
    logging.getLogger("kagglehub.clients").warning("A newer version is available")
    assert capsys.readouterr().out == ""


def test_added_only_once(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    show_warnings_on_run_page()
    show_warnings_on_run_page()
    handlers = logging.getLogger().handlers
    assert sum(isinstance(handler, AnnotationHandler) for handler in handlers) == 1


def test_nothing_outside_github_actions(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    show_warnings_on_run_page()
    logging.getLogger("__main__").warning("Keeping the last INE values")
    assert capsys.readouterr().out == ""

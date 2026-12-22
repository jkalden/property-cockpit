"""Real data never inside a git repository, and never without the marker."""
from __future__ import annotations

import json

import pytest

from cockpit import paths


def test_refuses_a_folder_inside_a_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    with pytest.raises(paths.DataDirError, match="inside the git repository"):
        paths.init_data_dir(repo / "deep" / "data", "real")


def test_refuses_an_existing_folder_that_is_not_empty(tmp_path):
    d = tmp_path / "d"
    d.mkdir()
    (d / "something.txt").write_text("x")
    with pytest.raises(paths.DataDirError, match="not empty"):
        paths.init_data_dir(d, "real")


def test_needs_the_environment_variable(monkeypatch):
    monkeypatch.delenv(paths.DATA_ENV, raising=False)
    with pytest.raises(paths.DataDirError, match="not set"):
        paths.current()


def test_a_folder_without_marker_is_refused(tmp_path, monkeypatch):
    d = tmp_path / "plain"
    d.mkdir()
    monkeypatch.setenv(paths.DATA_ENV, str(d))
    with pytest.raises(paths.DataDirError, match="not a cockpit data folder"):
        paths.current()


def test_a_folder_that_later_ends_up_in_a_repo_is_refused(tmp_path, monkeypatch):
    lay = paths.init_data_dir(tmp_path / "outer" / "data", "demo")
    (tmp_path / "outer" / ".git").mkdir()                  # someone ran git init above it
    monkeypatch.setenv(paths.DATA_ENV, str(lay.root))
    with pytest.raises(paths.DataDirError, match="inside the git repository"):
        paths.current()


def test_kind_is_checked(tmp_path, monkeypatch):
    lay = paths.init_data_dir(tmp_path / "data", "demo")
    monkeypatch.setenv(paths.DATA_ENV, str(lay.root))
    assert paths.current().kind == "demo"
    with pytest.raises(paths.DataDirError, match="holds demo data"):
        paths.current(expect_kind="real")


def test_marker_content(tmp_path):
    lay = paths.init_data_dir(tmp_path / "data", "real")
    rec = json.loads(lay.marker.read_text(encoding="utf-8"))
    assert rec["kind"] == "real" and len(rec["data_id"]) == 16 and rec["format"] == 1
    assert lay.documents.is_dir() and lay.tmp.is_dir()


def test_this_repository_is_a_repo():
    # the check the app relies on, against the real checkout (CI and the desktop both have .git)
    from conftest import REPO
    assert paths.inside_git_repo(REPO / "cockpit") == REPO

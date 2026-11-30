"""Window flows (needs a display: xvfb-run on Linux, the desktop on Windows)."""

import hashlib
import tkinter as tk

import pytest

from synth import GOOD, make_edf


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    from edf_relabel import gui
    monkeypatch.setattr(gui.messagebox, "askokcancel", lambda *a, **k: True)
    monkeypatch.setattr(gui.messagebox, "askyesno", lambda *a, **k: True)
    a = gui.App(root)
    root.update()
    yield a
    root.destroy()


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def by_name(app, name):
    return next(app.rows[i] for i in app.order if app.rows[i].path.name == name)


def test_full_flow(app, tmp_path):
    from edf_relabel import core
    d = tmp_path / "P01"
    make_edf(d / "day1.edf", GOOD)
    d2 = make_edf(d / "day2.edf", seed=1)
    d3 = make_edf(d / "sub" / "day3.edf", seed=2)
    d4 = make_edf(d / "day4.edf", unit="mV", seed=3)
    make_edf(d / "day5.edf", n=11, seed=4)
    original = {p: sha(p) for p in (d2, d3, d4)}

    app._add([d])
    assert app.source and app.source.path.name == "day1.edf"     # picked automatically
    states = {app.rows[i].path.name: app.rows[i].state for i in app.order}
    assert states == {"day1.edf": "source", "day2.edf": "ready", "day3.edf": "ready",
                      "day4.edf": "held", "day5.edf": "mismatch"}
    assert len(app._to_copy()) == 2

    app._include([by_name(app, "day4.edf")], True)
    assert len(app._to_copy()) == 3
    app._copy()
    for p in (d2, d3, d4):
        assert core.read_header(p).channel_labels == GOOD
        assert core.backup_path(p).exists()
    assert by_name(app, "day2.edf").state == "done"

    # restore one (selected), then clear the rest
    app.tree.selection_set(by_name(app, "day2.edf").iid)
    app._restore()
    assert sha(d2) == original[d2] and not core.backup_path(d2).exists()
    app.tree.selection_set(())
    app._clear_backups()
    assert not any(core.backup_path(p).exists() for p in (d3, d4))
    assert core.read_header(d3).channel_labels == GOOD


def test_default_named_source_refused(app, tmp_path):
    src = make_edf(tmp_path / "bad.edf")
    make_edf(tmp_path / "t" / "x.edf")
    app._set_source(src)
    app._add([tmp_path / "t"])
    assert app.source_error and not app._to_copy()
    assert str(app.b_copy.state()).count("disabled")


def test_reopen_shows_backups(app, tmp_path):
    from edf_relabel import core
    src = make_edf(tmp_path / "a.edf", GOOD)
    t = make_edf(tmp_path / "t" / "b.edf")
    core.copy_names(core.read_header(src), t)
    app._add([tmp_path / "t"])           # later session: only the fixed file
    row = by_name(app, "b.edf")
    assert row.backup
    app._clear_backups()
    assert not core.backup_path(t).exists()

from edf_relabel import cli, core
from synth import GOOD, make_edf


def test_cli_copy_restore_clear(tmp_path, capsys):
    src = make_edf(tmp_path / "a.edf", GOOD)
    t1 = make_edf(tmp_path / "t" / "b.edf")
    t2 = make_edf(tmp_path / "t" / "c.edf", [n + "x" for n in GOOD])
    assert cli.main(["copy", str(src), str(tmp_path / "t"), "--dry-run"]) == 1   # c is held
    assert core.read_header(t1).channel_labels != GOOD
    assert cli.main(["copy", str(src), str(tmp_path / "t"), "--include-held"]) == 0
    assert core.read_header(t1).channel_labels == GOOD
    assert core.read_header(t2).channel_labels == GOOD
    assert cli.main(["restore", str(t2)]) == 0
    assert core.read_header(t2).channel_labels != GOOD
    assert cli.main(["clear-backups", str(tmp_path / "t")]) == 0
    assert not core.backup_path(t1).exists()
    assert "backup deleted" in capsys.readouterr().out

import hashlib

import pyedflib
import pytest

from edf_relabel import core
from synth import GOOD, make_edf


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def body(p):
    h = core.read_header(p)
    return p.read_bytes()[len(h.raw):]


def test_copy_names_changes_only_labels(tmp_path):
    src = make_edf(tmp_path / "day1.edf", GOOD)
    tgt = make_edf(tmp_path / "day2.edf", seed=1)
    before = tgt.read_bytes()
    s = core.read_header(src)
    assert core.compare(s, core.read_header(tgt)).status == core.READY

    new, made = core.copy_names(s, tgt)
    after = tgt.read_bytes()
    assert made and core.backup_path(tgt).exists()
    assert len(after) == len(before)
    assert new.channel_labels == GOOD
    # every byte outside the label block is unchanged
    lb = 256 + 16 * new.ns
    assert after[:256] == before[:256] and after[lb:] == before[lb:]
    # annotation signal label kept
    assert "EDF Annotations" in new.labels
    # readers see the new names and the same signal + annotations
    with pyedflib.EdfReader(str(tgt)) as r:
        assert r.getSignalLabels() == GOOD
        assert r.readAnnotations()[2][0] == "Lights off"


def test_restore_and_clear(tmp_path):
    src = make_edf(tmp_path / "a.edf", GOOD)
    tgt = make_edf(tmp_path / "b.edf", seed=2)
    original = sha(tgt)
    core.copy_names(core.read_header(src), tgt)
    assert sha(tgt) != original
    core.restore(tgt)
    assert sha(tgt) == original
    assert not core.backup_path(tgt).exists()

    core.copy_names(core.read_header(src), tgt)
    assert core.clear_backup(tgt)
    assert not core.backup_path(tgt).exists()
    with pytest.raises(core.EdfError):
        core.restore(tgt)


def test_second_run_keeps_first_backup(tmp_path):
    good2 = GOOD[:-1] + ["SpO2"]
    src = make_edf(tmp_path / "a.edf", GOOD)
    src2 = make_edf(tmp_path / "c.edf", good2)
    tgt = make_edf(tmp_path / "b.edf")
    original = sha(tgt)
    core.copy_names(core.read_header(src), tgt)
    _, made = core.copy_names(core.read_header(src2), tgt)
    assert not made
    core.restore(tgt)
    assert sha(tgt) == original


def test_matches_and_held(tmp_path):
    src = core.read_header(make_edf(tmp_path / "a.edf", GOOD))
    same = core.read_header(make_edf(tmp_path / "b.edf", GOOD))
    assert core.compare(src, same).status == core.MATCHES
    own = core.read_header(make_edf(tmp_path / "c.edf", [n + "x" for n in GOOD]))
    c = core.compare(src, own)
    assert c.status == core.HELD and "own channel names" in c.cautions[0]
    unit = core.read_header(make_edf(tmp_path / "d.edf", unit="mV"))
    c = core.compare(src, unit)
    assert c.status == core.HELD and any("Unit" in x for x in c.cautions)
    pat = core.read_header(make_edf(tmp_path / "e.edf", patient="P02"))
    assert core.compare(src, pat).status == core.HELD


@pytest.mark.parametrize("kw,msg", [
    ({"n": 11}, "channels"),
    ({"bdf": True}, "format"),
    ({"fs_override": {3: 512}}, "sampling rate"),
    ({"annotations": False}, None),     # pyedflib still writes the annotation signal
])
def test_mismatch_refused(tmp_path, kw, msg):
    src = core.read_header(make_edf(tmp_path / "a.edf", GOOD))
    tgt = make_edf(tmp_path / "b.edf", **kw)
    c = core.compare(src, core.read_header(tgt))
    if msg is None:
        return
    assert c.status == core.MISMATCH and msg in " ".join(c.problems)
    before = sha(tgt)
    with pytest.raises(core.EdfError):
        core.copy_names(src, tgt)
    assert sha(tgt) == before and not core.backup_path(tgt).exists()


def test_bdf_works(tmp_path):
    src = make_edf(tmp_path / "a.bdf", GOOD, bdf=True)
    tgt = make_edf(tmp_path / "b.bdf", bdf=True)
    data = body(tgt)
    new, _ = core.copy_names(core.read_header(src), tgt)
    assert new.channel_labels == GOOD and body(tgt) == data


def test_read_only_target(tmp_path):
    src = make_edf(tmp_path / "a.edf", GOOD)
    tgt = make_edf(tmp_path / "b.edf")
    tgt.chmod(0o444)
    try:
        import os
        if os.access(tgt, os.W_OK):      # running as root: can't test this
            pytest.skip("root can write read-only files")
        with pytest.raises(core.EdfError, match="read-only"):
            core.copy_names(core.read_header(src), tgt)
    finally:
        tgt.chmod(0o644)


def test_not_edf(tmp_path):
    p = tmp_path / "x.edf"
    p.write_bytes(b"hello" * 100)
    with pytest.raises(core.EdfError):
        core.read_header(p)


def test_find_edfs(tmp_path):
    make_edf(tmp_path / "s" / "a.edf")
    make_edf(tmp_path / "s" / "sub" / "b.EDF")
    (tmp_path / "s" / "note.txt").write_text("x")
    assert len(core.find_edfs([tmp_path / "s"], recursive=True)) == 2
    assert len(core.find_edfs([tmp_path / "s"], recursive=False)) == 1


def test_looks_default():
    assert core.looks_default(["C1", "C2", "Ch 3", "", "EEG 5"])
    assert not core.looks_default(GOOD)

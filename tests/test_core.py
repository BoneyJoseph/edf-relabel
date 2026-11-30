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


@pytest.mark.parametrize("kw", [
    {"unit": "mV"},                      # units/ranges no longer compared
    {"pmax": 1000.0},
    {"fs_override": {3: 512}},           # sampling-rate drift doesn't block
    {"fs": 250},
    {"bdf": True},                       # EDF vs BDF doesn't matter for names
    {"plus": False},                     # no annotation signal: names still map by order
])
def test_differences_that_dont_stop_it(tmp_path, kw):
    src = core.read_header(make_edf(tmp_path / "a.edf", GOOD))
    tgt = make_edf(tmp_path / ("b.bdf" if kw.get("bdf") else "b.edf"), **kw)
    c = core.compare(src, core.read_header(tgt))
    assert c.status == core.READY and not c.notes
    new, _ = core.copy_names(src, tgt)
    assert new.channel_labels == GOOD
    assert new.labels.count("EDF Annotations") + new.labels.count("BDF Annotations") == \
        (1 if kw.get("plus", True) else 0)


def test_annotation_kept_when_source_is_plain(tmp_path):
    src = core.read_header(make_edf(tmp_path / "a.edf", GOOD, plus=False))
    tgt = make_edf(tmp_path / "b.edf")
    new, _ = core.copy_names(src, tgt)
    assert new.channel_labels == GOOD and "EDF Annotations" in new.labels
    with pyedflib.EdfReader(str(tgt)) as r:
        assert r.readAnnotations()[2][0] == "Lights off"


def test_notes(tmp_path):
    from datetime import datetime
    src = core.read_header(make_edf(tmp_path / "a.edf", GOOD, start=datetime(2026, 3, 1, 5)))
    pat = core.read_header(make_edf(tmp_path / "b.edf", patient="P02"))
    c = core.compare(src, pat)
    assert c.status == core.READY and "patient" in c.notes[0]
    far = core.read_header(make_edf(tmp_path / "c.edf", start=datetime(2026, 5, 1, 5)))
    c = core.compare(src, far)            # dates are ignored: long admissions happen
    assert c.status == core.READY and not c.notes


def test_mismatch_refused(tmp_path):
    src = core.read_header(make_edf(tmp_path / "a.edf", GOOD))
    tgt = make_edf(tmp_path / "b.edf", n=11)
    c = core.compare(src, core.read_header(tgt))
    assert c.status == core.MISMATCH and "11 channels vs 12" in c.problems[0]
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

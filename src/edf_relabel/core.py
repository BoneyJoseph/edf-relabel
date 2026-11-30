"""Copy channel names from a good EDF/BDF to EDFs of the same recording session.

Only the 16-byte channel label fields in the target's header are rewritten, in
place. Nothing else in the file changes: no other header field, no sample, no
annotation. Before the first change a copy of the target's original header is
saved next to it (``<file>.names-backup``) so the old names can be restored;
the backup can be deleted once the result has been checked.

A target is only changed when its layout matches the source exactly (same
format, number of signals, annotation signal position, samples per record for
every signal and record duration). Units, ranges and the patient field are
compared too; when one of those differs, or the target already has names of its
own, the target is held back until it is included on purpose.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

EDF_EXTENSIONS = (".edf", ".bdf")
ANNOT_LABELS = ("EDF Annotations", "BDF Annotations")
LABEL_LEN = 16
BACKUP_SUFFIX = ".names-backup"

# per-signal header fields (name, width), in file order
FIELDS = (("label", 16), ("transducer", 80), ("unit", 8), ("pmin", 8), ("pmax", 8),
          ("dmin", 8), ("dmax", 8), ("prefilter", 80), ("spr", 8), ("reserved", 32))

DEFAULT_NAME = re.compile(r"^(c|ch|chan|channel|eeg|e|x|dc|aux|input|in)\s*[-_ ]?\d+$", re.I)


class EdfError(Exception):
    pass


# ---------------------------------------------------------------------------
# reading headers
# ---------------------------------------------------------------------------

@dataclass
class Header:
    path: Path
    raw: bytes                       # the whole header (256 * (ns + 1) bytes)
    ns: int
    fields: dict[str, list[bytes]]
    size: int                        # file size in bytes

    @property
    def bdf(self) -> bool:
        return self.raw[:1] == b"\xff"

    @property
    def kind(self) -> str:
        plus = self.raw[192:197] in (b"EDF+C", b"EDF+D", b"BDF+C", b"BDF+D")
        return ("BDF" if self.bdf else "EDF") + ("+" if plus else "")

    @property
    def patient(self) -> str:
        return self.raw[8:88].decode("latin-1").strip()

    @property
    def rec_dur(self) -> str:
        return self.raw[244:252].decode("latin-1").strip()

    @property
    def start(self) -> str:
        d = self.raw[168:176].decode("latin-1")
        t = self.raw[176:184].decode("latin-1").replace(".", ":")
        try:
            dd, mm, yy = (int(x) for x in d.split("."))
            yyyy = 1900 + yy if yy >= 85 else 2000 + yy
            # EDF+ keeps the 4-digit year in the recording field ("Startdate 30-NOV-2026 ...")
            rec = self.raw[88:168].decode("latin-1").split()
            if len(rec) > 1 and rec[0] == "Startdate" and rec[1][-4:].isdigit():
                yyyy = int(rec[1][-4:])
            return f"{yyyy:04d}-{mm:02d}-{dd:02d} {t}"
        except ValueError:
            return f"{d} {t}"

    def text(self, name: str) -> list[str]:
        return [x.decode("latin-1").strip() for x in self.fields[name]]

    @property
    def labels(self) -> list[str]:
        return self.text("label")

    @property
    def annotation_index(self) -> list[int]:
        return [i for i, lb in enumerate(self.labels) if lb in ANNOT_LABELS]

    @property
    def channels(self) -> list[int]:
        return [i for i, lb in enumerate(self.labels) if lb not in ANNOT_LABELS]

    @property
    def channel_labels(self) -> list[str]:
        lbs = self.labels
        return [lbs[i] for i in self.channels]

    def fs(self) -> list[float]:
        try:
            dur = float(self.rec_dur)
            return [int(self.fields["spr"][i]) / dur if dur else 0.0 for i in self.channels]
        except ValueError:
            return []

    @property
    def label_block(self) -> bytes:
        return self.raw[256:256 + LABEL_LEN * self.ns]


def is_edf(path: Path) -> bool:
    return Path(path).suffix.lower() in EDF_EXTENSIONS


def parse_header(raw: bytes, path: Path, size: int) -> Header:
    if len(raw) < 256:
        raise EdfError("too short to be an EDF/BDF file")
    if raw[:1] not in (b"0", b"\xff"):
        raise EdfError("not an EDF/BDF file")
    try:
        ns = int(raw[252:256])
        hb = int(raw[184:192])
    except ValueError:
        raise EdfError("not an EDF/BDF file (header numbers unreadable)") from None
    if not (0 < ns < 10000) or hb != 256 * (ns + 1):
        raise EdfError("not an EDF/BDF file (header size doesn't match)")
    if len(raw) < hb:
        raise EdfError("header is truncated")
    raw = raw[:hb]
    fields: dict[str, list[bytes]] = {}
    off = 256
    for name, w in FIELDS:
        fields[name] = [raw[off + k * w:off + (k + 1) * w] for k in range(ns)]
        off += w * ns
    try:
        [int(x) for x in fields["spr"]]
    except ValueError:
        raise EdfError("header has unreadable samples-per-record") from None
    return Header(Path(path), raw, ns, fields, size)


def read_header(path: Path) -> Header:
    path = Path(path)
    with open(path, "rb") as f:
        head = f.read(256)
        if len(head) < 256:
            raise EdfError("too short to be an EDF/BDF file")
        try:
            hb = int(head[184:192])
        except ValueError:
            raise EdfError("not an EDF/BDF file (header numbers unreadable)") from None
        if not (512 <= hb <= 256 * 10000):
            raise EdfError("not an EDF/BDF file (header size unreadable)")
        raw = head + f.read(hb - 256)
        size = os.fstat(f.fileno()).st_size
    return parse_header(raw, path, size)


def looks_default(names: list[str]) -> bool:
    """True when most names are generic (C1, Ch 12, X3, blank...), not a real montage."""
    if not names:
        return True
    generic = sum(bool(DEFAULT_NAME.match(n.strip())) or not n.strip() for n in names)
    return generic >= 0.8 * len(names)


# ---------------------------------------------------------------------------
# comparing a target with the source
# ---------------------------------------------------------------------------

READY, MATCHES, HELD, MISMATCH = "ready", "matches", "held", "mismatch"


@dataclass
class Check:
    status: str                              # ready | matches | held | mismatch
    problems: list[str] = field(default_factory=list)   # why it can't be changed
    cautions: list[str] = field(default_factory=list)   # why it is held back
    changes: int = 0                         # number of labels that would change
    short: str = ""                          # first reason, in a few words


def _diff_list(what: str, src: list[str], tgt: list[str], idx: list[int],
               labels: list[str], limit: int = 3) -> str | None:
    bad = [i for i in idx if src[i] != tgt[i]]
    if not bad:
        return None
    shown = ", ".join(f"{labels[i] or f'#{i + 1}'} ({tgt[i] or 'blank'} vs {src[i] or 'blank'})"
                      for i in bad[:limit])
    more = f" and {len(bad) - limit} more" if len(bad) > limit else ""
    return f"{what} differs on {len(bad)} channel{'s' * (len(bad) != 1)}: {shown}{more}"


def compare(src: Header, tgt: Header) -> Check:
    """Can the source's names be written onto the target?"""
    problems: list[str] = []
    if src.bdf != tgt.bdf:
        problems.append(f"format differs ({tgt.kind} vs source {src.kind})")
    if src.ns != tgt.ns:
        problems.append(f"{len(tgt.channels)} channels vs {len(src.channels)} in the source"
                        if len(src.annotation_index) == len(tgt.annotation_index)
                        else f"{tgt.ns} signals vs {src.ns} in the source")
        return Check(MISMATCH, problems)
    if src.annotation_index != tgt.annotation_index:
        problems.append("annotation signal is in a different place")
    if src.rec_dur != tgt.rec_dur:
        problems.append(f"record duration {tgt.rec_dur} s vs {src.rec_dur} s in the source")
    s_spr, t_spr = src.text("spr"), tgt.text("spr")
    bad = [i for i in range(src.ns) if s_spr[i] != t_spr[i]]
    if bad:
        fs_note = ""
        try:
            dur = float(src.rec_dur)
            if dur:
                fs_note = (f" (e.g. channel {bad[0] + 1}: {int(t_spr[bad[0]]) / dur:g} Hz vs "
                           f"{int(s_spr[bad[0]]) / dur:g} Hz)")
        except ValueError:
            pass
        problems.append(f"sampling rate differs on {len(bad)} channel"
                        f"{'s' * (len(bad) != 1)}{fs_note}")
    if problems:
        return Check(MISMATCH, problems)

    chans = src.channels
    s_lab = src.labels
    cautions, shorts = [], []
    for name, what, short in (("unit", "unit", "units differ"),
                              ("pmin", "physical minimum", "ranges differ"),
                              ("pmax", "physical maximum", "ranges differ"),
                              ("dmin", "digital minimum", "ranges differ"),
                              ("dmax", "digital maximum", "ranges differ")):
        d = _diff_list(what.capitalize(), src.text(name), tgt.text(name), chans, s_lab)
        if d:
            cautions.append(d)
            shorts.append(short)
    if src.patient != tgt.patient:
        cautions.append("patient field differs from the source")
        shorts.append("patient field differs")

    changes = sum(src.fields["label"][i] != tgt.fields["label"][i] for i in chans)
    if changes == 0:
        return Check(MATCHES, cautions=cautions)
    if not looks_default(tgt.channel_labels):
        cautions.insert(0, "already has its own channel names, not default ones")
        shorts.insert(0, "has its own names")
    short = ", ".join(dict.fromkeys(shorts))
    return Check(HELD if cautions else READY, cautions=cautions, changes=changes, short=short)


# ---------------------------------------------------------------------------
# writing: patch in place, backup, restore
# ---------------------------------------------------------------------------

def backup_path(path: Path) -> Path:
    p = Path(path)
    return p.with_name(p.name + BACKUP_SUFFIX)


def _fsync_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _write_labels(path: Path, block: bytes, expect_raw: bytes) -> None:
    """Write the label block in place, after checking the header is still as read."""
    with open(path, "r+b") as f:
        current = f.read(len(expect_raw))
        if current != expect_raw:
            raise EdfError("the file changed since it was checked; add it again")
        f.seek(256)
        f.write(block)
        f.flush()
        os.fsync(f.fileno())


def _verify(path: Path, before: Header, block: bytes) -> Header:
    after = read_header(path)
    if after.size != before.size:
        raise EdfError("file size changed (should never happen)")
    if after.label_block != block:
        raise EdfError("names were not written correctly")
    rest_before = before.raw[:256] + before.raw[256 + len(block):]
    rest_after = after.raw[:256] + after.raw[256 + len(block):]
    if rest_before != rest_after:
        raise EdfError("other header fields changed (should never happen)")
    return after


def _friendly(e: OSError) -> str:
    if isinstance(e, PermissionError):
        return "can't write: the file is open in another program or read-only"
    return e.strerror or str(e)


def copy_names(src: Header, target: Path) -> tuple[Header, bool]:
    """Write the source's channel labels onto `target` in place.

    Returns (new header, whether a new backup was made). The annotation
    signal's label is left as it is. Raises EdfError when anything is off.
    """
    target = Path(target)
    try:
        tgt = read_header(target)
        chk = compare(src, tgt)
        if chk.status == MISMATCH:
            raise EdfError("; ".join(chk.problems))
        labels = list(tgt.fields["label"])
        for i in src.channels:
            labels[i] = src.fields["label"][i]
        block = b"".join(labels)
        if block == tgt.label_block:
            return tgt, False
        bak = backup_path(target)
        made = False
        if not bak.exists():               # keep the oldest backup: the true original
            _fsync_write(bak, tgt.raw)
            made = True
        _write_labels(target, block, tgt.raw)
        return _verify(target, tgt, block), made
    except OSError as e:
        raise EdfError(_friendly(e)) from None


def read_backup(target: Path) -> Header:
    target = Path(target)
    bak = backup_path(target)
    raw = bak.read_bytes()
    return parse_header(raw, target, -1)


def restore(target: Path) -> Header:
    """Put the original names back from the backup, then delete the backup."""
    target = Path(target)
    try:
        bak = backup_path(target)
        if not bak.exists():
            raise EdfError("no backup next to this file")
        old = read_backup(target)
        cur = read_header(target)
        if old.ns != cur.ns:
            raise EdfError("backup doesn't belong to this file (different signal count)")
        rest_old = old.raw[:256] + old.raw[256 + LABEL_LEN * old.ns:]
        rest_cur = cur.raw[:256] + cur.raw[256 + LABEL_LEN * cur.ns:]
        if rest_old != rest_cur:
            raise EdfError("backup doesn't match this file's header any more; left as is")
        if cur.label_block != old.label_block:
            _write_labels(target, old.label_block, cur.raw)
            cur = _verify(target, cur, old.label_block)
        bak.unlink()
        return cur
    except OSError as e:
        raise EdfError(_friendly(e)) from None


def clear_backup(target: Path) -> bool:
    bak = backup_path(Path(target))
    try:
        bak.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError as e:
        raise EdfError(_friendly(e)) from None


# ---------------------------------------------------------------------------
# finding files
# ---------------------------------------------------------------------------

def find_edfs(paths: list[Path], recursive: bool = True) -> list[Path]:
    out: list[Path] = []
    seen: set[str] = set()

    def add(p: Path) -> None:
        key = os.path.normcase(str(p.resolve()))
        if key not in seen:
            seen.add(key)
            out.append(p)

    for p in paths:
        p = Path(p)
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            for q in sorted(it, key=lambda x: str(x).lower()):
                if q.is_file() and is_edf(q):
                    add(q)
        elif p.is_file() and is_edf(p):
            add(p)
    return out


def same_file(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))

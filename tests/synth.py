"""Synthetic EDF+/BDF+ files for tests (no real data)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pyedflib

GOOD = ["Fp1", "Fp2", "F3", "F4", "C3", "C4", "LANT1", "LANT2", "RCM1", "RCM2", "EKG", "Pleth"]


def make_edf(path: Path, names: list[str] | None = None, *, n: int = 12, seconds: int = 20,
             fs: int = 256, bdf: bool = False, patient: str = "P01", unit: str = "uV",
             pmax: float = 3200.0, fs_override: dict[int, int] | None = None,
             annotations: bool = True, seed: int = 0, plus: bool = True,
             start=None) -> Path:
    names = names or [f"C{i + 1}" for i in range(n)]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if plus:
        ftype = pyedflib.FILETYPE_BDFPLUS if bdf else pyedflib.FILETYPE_EDFPLUS
    else:   # plain EDF/BDF: no annotation signal at all
        ftype = pyedflib.FILETYPE_BDF if bdf else pyedflib.FILETYPE_EDF
        annotations = False
    w = pyedflib.EdfWriter(str(path), len(names), file_type=ftype)
    rng = np.random.default_rng(seed)
    heads, data = [], []
    for i, name in enumerate(names):
        rate = (fs_override or {}).get(i, fs)
        heads.append({"label": name, "dimension": unit, "sample_frequency": rate,
                      "physical_max": pmax, "physical_min": -pmax,
                      "digital_max": 8388607 if bdf else 32767,
                      "digital_min": -8388608 if bdf else -32768,
                      "transducer": "", "prefilter": ""})
        data.append(rng.normal(0, 50, rate * seconds))
    w.setSignalHeaders(heads)
    w.setPatientCode(patient)
    if start is not None:
        w.setStartdatetime(start)
    if annotations:
        w.writeAnnotation(1.0, -1, "Lights off")
    w.writeSamples(data)
    w.close()
    return path

# BNEL EDF Relabel

Windows app that copies the channel names from a good EDF/BDF onto EDFs from the
**same recording session** that were exported with default names (C1, C2, …), as
NeuroWorks sometimes does for single days of a multi-day XLTEK recording.

Only the 16-character channel label fields in each target's header are rewritten,
**in place**. Nothing else in the file changes: no samples, no annotations, no other
header field (transducer, units, ranges, prefilter, patient, dates stay as they are).
A 24 h file is fixed in well under a second, with no extra disk space for a copy.

> Research use only · Not certified for clinical accuracy. Only use a source from the
> same session, with the same montage and acquisition settings, and check the renamed
> files before deleting the backups.

## Using the app

1. **Source (right names):** drop the EDF with the right names on the Source card, or
   use the button beside the path. If you drop a whole admission folder first, a file
   with real names is picked as the source automatically (only when all such files carry
   the same names).
2. **Targets:** drop one or more EDFs, or folders (subfolders included unless unticked),
   anywhere else in the window, or use **Add folder** / **Add files**.
3. **Copy names** writes the source's names into every target marked *Ready*.
4. Check the renamed files (e.g. in Persyst: does EKG look like an ECG?), then
   **Clear backups**. **Restore names** puts the original names back instead.

Each target is checked against the source first. Hover a row for details.

| Status | Meaning |
|---|---|
| **Ready** | Same layout as the source and default names: will be fixed. |
| **Held back** | Same layout, but the target already has its own names, or units, physical/digital ranges or the patient field differ. Right-click → *Include anyway* to fix it on purpose. |
| **Can't change** | Different format (EDF vs BDF), number of channels, annotation position, record duration or sampling rate on any channel. Never written to. |
| **Names match** | Already has the source's names. |

### Backups

Before the first change, the target's original header (a few kB) is saved next to it
as `<file>.edf.names-backup`. A second run on the same file keeps the first backup, so the
true original can always be restored. Backups stay until you delete them with
**Clear backups** (selected rows, or all rows with a backup). Re-adding a folder in a
later session shows which files still have backups, so they can be cleared then.
*Restore names* deletes the backup once the original names are back.

After writing, the app re-reads each header and checks that the names are the
source's, the file size is unchanged and every other header byte is identical.

Files open in another program (e.g. a viewer that locks the file) can't be changed;
close them and try again. The file's modified time becomes the time of the change.

## Command line

The same `.exe` (or `edf-relabel` when installed with pip) works from a terminal:

```
"BNEL EDF Relabel.exe" copy SOURCE.edf TARGET_FOLDER_OR_FILES... [--include-held] [--dry-run]
"BNEL EDF Relabel.exe" restore TARGETS...
"BNEL EDF Relabel.exe" clear-backups TARGETS...
```

## Build

Every push to `main` builds `BNEL-EDF-Relabel-<version>-Windows-x64.zip` on GitHub
Actions (Actions → run → Artifacts); a `v*` tag attaches it to a Release. The build
also runs the packaged app on synthetic EDFs (copy, restore, clear) and takes a
screenshot of its window.

```
pip install -e ".[test]"
python -m pytest -q        # Linux: xvfb-run -a python -m pytest -q
python -m edf_relabel      # run from source
```

## Versions

| Version | Changes |
|---|---|
| 1.0.0 | First version: source/targets, in-place label copy with header backup, checks, restore, clear backups, command line |

Boney Joseph, M.B.B.S. | Bioelectronics Neurophysiology and Engineering Lab

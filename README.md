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

Names are copied by channel order: the source's 1st channel name goes onto the
target's 1st channel, and so on. The annotation signal is skipped on both sides,
wherever it sits, so it is never renamed. Hover a row for details.

| Status | Meaning |
|---|---|
| **Ready** | Same number of channels as the source and default names: will be fixed. If the patient field differs from the source, the row says so (amber) but is still fixed. |
| **Held back** | The target already has its own names. Right-click → *Include anyway* to fix it on purpose. |
| **Can't change** | Different number of channels: there is no right mapping. Never written to. |
| **Names match** | Already has the source's names. |

Sampling rate, record duration, units, ranges, EDF vs BDF and recording dates are
**not** compared: they can differ between days of one session (machines drift
slightly, admissions can run for weeks) without changing the channel order. The app
trusts that the montage didn't change within the session; checking the renamed files
before clearing the backups is what confirms it.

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
| 1.0.1 | Checks relaxed to what affects the name mapping: only a different channel count stops a copy; own names hold a file back; patient field is a note. Sampling rate, record duration, units, ranges, EDF vs BDF and dates no longer compared. Annotation signal skipped wherever it sits. |
| 1.0.0 | First version: source/targets, in-place label copy with header backup, checks, restore, clear backups, command line |

Boney Joseph, M.B.B.S. | Bioelectronics Neurophysiology and Engineering Lab

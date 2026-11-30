"""Entry point of the app (and `python -m edf_relabel`).

* no arguments, or only paths (files dropped on the .exe icon): open the window
  (the first file becomes the source when nothing else is known, the rest targets)
* `copy ...`, `restore ...`, `clear-backups ...` or options: command line
"""

import os
import sys
from pathlib import Path

COMMANDS = ("copy", "restore", "clear-backups")


def main() -> None:
    args = sys.argv[1:]
    if args and (args[0] in COMMANDS or args[0].startswith("-")):
        if sys.stdout is None:          # windowed .exe has no console
            sys.stdout = sys.stderr = open(os.devnull, "w")
        from .cli import main as cli_main
        sys.exit(cli_main(args))
    from .gui import main as gui_main
    gui_main([Path(a) for a in args if Path(a).exists()])


if __name__ == "__main__":
    main()

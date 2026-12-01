"""The version folder the print check swaps, and the copy it keeps of it so a killed run can be undone.

Whether the folder must be put back is read from what is on disk, never from what a run meant to do: a kept copy under
its own name is whole, and as long as it is there the folder may hold anything. While the copy is being made or deleted
it has another name, and then the folder is whole. So putting back is right after a kill at any point, and again after
a kill of the put-back itself.

Standard library only: scripts/print-check.sh also runs it on the host. At its end it puts back what it swapped itself;
before anything else it recovers from an earlier run that was killed, naming the folder in which that saves what it finds:
    python3 src/tools/version_folder.py <templates folder> <credential configuration id> <folder for the kept copy>
                                        [<folder for what a recovery finds>]
"""

from __future__ import annotations

import itertools
import shutil
import sys
from pathlib import Path

VERSION = "v1"  # the version ait-mimoto prints (src/mimoto)


class VersionFolder:
    def __init__(self, templates: Path, credential: str, kept_in: Path):
        self.credential = credential
        self.name = f"{credential}/{VERSION}"
        self.path = templates / credential / VERSION
        self.kept = kept_in / credential
        self.partial = kept_in / f"{credential}.partial"  # a copy being made or deleted

    def keep(self) -> None:
        """Copy the folder aside. Call it before the folder is changed, with no kept copy there (put_back's end state)."""
        shutil.copytree(self.path, self.partial, symlinks=True)
        self.partial.rename(self.kept)

    def put_back(self) -> bool:
        """Make the folder what it was when the copy was kept, and delete the copy; False when there is none."""
        if self.partial.exists():
            shutil.rmtree(self.partial)
        if not self.kept.exists():
            return False
        if self.path.exists():
            shutil.rmtree(self.path)
        shutil.copytree(self.kept, self.path, symlinks=True)
        self.kept.rename(self.partial)
        shutil.rmtree(self.partial)
        return True

    def recover(self, saved_in: Path) -> bool:
        """put_back() for a later run, which can't know what was done to the folder meanwhile: move the folder it finds
        to a new place in saved_in, and say where, instead of deleting it. Nothing that is there is ever overwritten."""
        if self.kept.exists() and self.path.exists():
            place = next(p for n in itertools.count(1) if not (p := saved_in / f"{self.credential}-{n}").exists())
            print(f"an earlier print check was killed: what is in the version folder {self.name} now is saved in {place}",
                  flush=True)
            place.parent.mkdir(exist_ok=True)
            self.path.rename(place)
        return self.put_back()


if __name__ == "__main__":
    import fcntl  # the print check runs on Linux; the class above is imported anywhere
    import os

    # A SIGKILLed print check's own put-back may still be at work when the next one starts: wait for it to end.
    fcntl.flock(os.open(sys.argv[3], os.O_RDONLY), fcntl.LOCK_EX)
    folder = VersionFolder(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]))
    if folder.recover(Path(sys.argv[4])) if sys.argv[4:] else folder.put_back():
        print(f"put the version folder {folder.name} back as it was before an interrupted print check")

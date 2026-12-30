"""Write the licenses of Python and every installed package to one text file.

    python python_notices.py OUTPUT

build.py runs it in the environment the backend is frozen from, so the result matches
the packages in that OS's installer. It fails if a package has no license text.
"""

from __future__ import annotations

import os
import re
import sys
from importlib.metadata import Distribution, distributions
from pathlib import Path

# Texts for packages that ship no license file, or that embed something with its own.
EXTRA_TEXTS = Path(__file__).resolve().parent / "licenses"
LICENSE_FILE = re.compile(r"(licen[cs]e|copying|notice|thirdpartynotices)", re.IGNORECASE)
RULE = "=" * 80


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").strip()


def extra_text(name: str) -> list[str]:
    path = EXTRA_TEXTS / f"{name}.txt"
    return [read(path)] if path.exists() else []


def section(title: str, texts: list[str]) -> str:
    if not texts:
        sys.exit(f"{title} ships no license file. Add its license text to {EXTRA_TEXTS}.")
    return "\n\n".join([f"{RULE}\n{title}\n{RULE}", *dict.fromkeys(texts)]) + "\n"


def python_section() -> str:
    stdlib = Path(os.__file__).parent
    candidates = [folder / "LICENSE.txt" for folder in (stdlib, stdlib.parent, Path(sys.base_prefix))]
    texts = [read(path) for path in candidates if path.exists()][:1]
    if not texts:
        sys.exit(f"No LICENSE.txt found for the Python in {sys.base_prefix}")
    return section(f"Python {sys.version.split()[0]} (PSF-2.0)", texts + extra_text("python"))


def package_section(dist: Distribution) -> str:
    files = [
        Path(dist.locate_file(f))
        for f in dist.files or []
        if LICENSE_FILE.match(f.name) and f.suffix not in (".py", ".pyc")
    ]
    texts = [read(path) for path in sorted(files) if path.exists()]
    return section(f"{dist.name} {dist.version}", texts + extra_text(dist.name))


def main() -> None:
    packages = sorted(distributions(), key=lambda dist: dist.name.lower())
    sections = [python_section(), *(package_section(dist) for dist in packages)]
    # A package can be found twice: in the venv and in the environment of `uv run --with`.
    Path(sys.argv[1]).write_text("\n\n".join(dict.fromkeys(sections)), encoding="utf-8")


if __name__ == "__main__":
    main()

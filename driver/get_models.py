"""Download GNM and ViNT, and check that they are exactly the files Bob was tested with."""
from __future__ import annotations

import hashlib
import os
import urllib.request
from pathlib import Path

FOLDER = Path(__file__).resolve().parent / "models"
SOURCE = "https://huggingface.co/LearningMae/vnm_zeroshot_eval/resolve/main/models/"
FILES = {"gnm.onnx": ("GNM/gnm.onnx", "5c2525cb2d42b2a7d8174d00345285b7ee5acff5232a6fc91a7531b19b145652"), "vint.onnx": ("ViNT/vint.onnx", "092fb24e9f73c6ea1a42e07442232e73b98a920195fc1b550e4aed52c3f43304")}


def digest(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def get(folder: Path = FOLDER, fetch=urllib.request.urlretrieve, say=print) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, (path, want) in FILES.items():
        target = folder / name
        if target.is_file() and digest(target) == want:
            say(f"{name}: already here")
            continue
        say(f"{name}: downloading...")
        part = target.with_name(name + ".part")
        fetch(SOURCE + path, part)
        if digest(part) != want:
            part.unlink()
            raise SystemExit(f"{name} is not the file that was expected, so it was thrown away")
        os.replace(part, target)
        say(f"{name}: ok")

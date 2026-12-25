"""Where the served model lives, and a manifest that says exactly which one it is.

    python -m semantiguard.manifest <model folder>     write a manifest for an existing model

The manifest checks integrity (files are the ones it was written for), not authenticity: whoever can rewrite the
folder can rewrite the manifest too.
"""
import datetime
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_DIR = os.path.abspath(os.getenv("AEGIS_MODEL_DIR") or os.path.join(ROOT, "data", "models", "semantiguard"))
NAME = "manifest.json"


def _hashes(folder):
    out = {}
    for base, _, files in os.walk(folder):
        for name in files:
            if name != NAME:
                path = os.path.join(base, name)
                with open(path, "rb") as handle:
                    digest = hashlib.file_digest(handle, "sha256").hexdigest()
                out[os.path.relpath(path, folder).replace(os.sep, "/")] = digest
    return dict(sorted(out.items()))


def write(folder, **details):
    files = _hashes(folder)
    try:
        commit = subprocess.check_output(["git", "describe", "--always", "--dirty"], text=True, cwd=ROOT,
                                         stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"
    data = {"version": hashlib.sha256(json.dumps(files).encode()).hexdigest()[:12], "commit": commit,
            "created": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "files": files, **details}
    with open(os.path.join(folder, NAME), "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=2)
    return data


def verify(folder):
    """The model's version. Raises if there is no manifest or a file differs from it."""
    with open(os.path.join(folder, NAME), encoding="utf-8") as handle:
        data = json.load(handle)
    if _hashes(folder) != data["files"]:
        raise ValueError(f"model files in {folder} do not match {NAME}")
    return data["version"]


if __name__ == "__main__":
    print(write(sys.argv[1], note="written for an existing model")["version"])

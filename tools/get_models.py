"""Gets the three models MixClip runs on (about 630 MB) into models\\, from where their makers publish them. For a copy
run from its source; the installer brings them. Each file is checked against a known SHA-256, so a changed or half
download is never used. What's already there, or in another program's usual cache, isn't downloaded again.

    .venv\\Scripts\\python tools\\get_models.py
"""
from __future__ import annotations

import hashlib
import io
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

MODELS = Path(__file__).resolve().parents[1] / "models"
RTMO = "https://download.openmmlab.com/mmpose/v1/projects/rtmo/onnx_sdk/rtmo-m_16xb16-600e_body7-640x640-39e78cc4_20231211.zip"
BEATS = "https://cloud.cp.jku.at/public.php/dav/files/7ik4RrBKTS273gp/final0.ckpt"
SPEECH_REV = "536b0662742c02347bc0e980a01041f333bce120"
SPEECH = f"https://huggingface.co/Systran/faster-whisper-small/resolve/{SPEECH_REV}/"
FILES = {
    "rtmo-m/end2end.onnx": "750d872151ff4652f02c738efc3a547e112ce9b688fe920bc17f948e8c3afdac",
    "beat_this-final0.ckpt": "8c328b45f59d8dd3dff219253ff6a8d6482be57d0133a29140e2febbf8eb8331",
    "faster-whisper-small/config.json": "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828",
    "faster-whisper-small/tokenizer.json": "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    "faster-whisper-small/vocabulary.txt": "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    "faster-whisper-small/model.bin": "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671",
}


def url(name: str) -> str:
    return RTMO if name.startswith("rtmo") else BEATS if name.startswith("beat") else SPEECH + name.rsplit("/", 1)[-1]


def right(p: Path, name: str) -> bool:
    if not p.is_file():
        return False
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == FILES[name]


def have(name: str) -> Path | None:
    """The file if this computer already has it: in models\\, or where beat_this and faster-whisper keep theirs."""
    cache = Path.home() / ".cache"
    for p in (MODELS / name, cache / "torch/hub/checkpoints" / name,
              cache / "huggingface/hub/models--Systran--faster-whisper-small/snapshots" / SPEECH_REV / name.rsplit("/", 1)[-1]):
        if right(p, name):
            return p
    return None


def get(name: str) -> None:
    to = MODELS / name
    to.parent.mkdir(parents=True, exist_ok=True)
    part = to.with_name(to.name + ".part")
    src = have(name)
    if src == to:
        print(f"  {name}: already there")
        return
    if src:
        shutil.copyfile(src, part)
    else:
        print(f"  {name}: downloading...", flush=True)
        with urllib.request.urlopen(url(name)) as r, open(part, "wb") as f:
            if url(name).endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(r.read())) as z, z.open(next(n for n in z.namelist() if n.endswith("end2end.onnx"))) as m:
                    shutil.copyfileobj(m, f)
            else:
                shutil.copyfileobj(r, f)
    if not right(part, name):
        part.unlink()
        sys.exit(f"{name} isn't the file MixClip was made with, so it wasn't kept. It came from {src or url(name)}")
    part.replace(to)
    print(f"  {name}: done")


if __name__ == "__main__":
    for n in FILES:
        get(n)
    print("All the models are in " + str(MODELS))

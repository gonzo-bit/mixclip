"""Puts everything MixClip needs in one folder, packaging\\build\\MixClip, ready for the installer (MixClip.iss).

  .venv\\Scripts\\python packaging\\build.py            the folder
  then: ISCC.exe packaging\\MixClip.iss                 dist\\MixClip-Setup-<version>.exe

What goes in: Python itself, the packages from .venv (without the test and build tools, and with PyTorch's processor
version in place of the graphics-card one, which is 3 GB), FFmpeg, the three models, the screen, the engine and the
licences. It stops if anything personal would go out with it. The downloads it needs: packaging\\cache-README.md.
"""
from __future__ import annotations

import compileall
import importlib.metadata as md
import os
import py_compile
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))
import get_models  # noqa: E402

ROOT, CACHE, OUT = HERE.parent, HERE / "cache", HERE / "build" / "MixClip"
SITE = ROOT / ".venv" / "Lib" / "site-packages"
BASE = Path(sys.base_prefix)
SKIP = {"pip", "setuptools", "pytest", "iniconfig", "pluggy", "pygments", "hf-xet", "av",
        "torch", "torchaudio"}   # PyAV: its FFmpeg is GPL, and MixClip never uses it; torch comes from the wheels
SYSTEM_DLLS = ("msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_atomic_wait.dll", "vcruntime140_threads.dll",
               "vcomp140.dll", "concrt140.dll")   # Microsoft's C++ runtime, which may be passed on beside an app
NO_PYC = shutil.ignore_patterns("__pycache__", "*.pyc")
WORDS = ROOT / "personal" / "words.txt"   # your own list of words that must not go out, one a line; not shared
OWN = re.compile("|".join([r"C:\\+Users", *(w for w in (WORDS.read_text(encoding="utf-8").splitlines() if WORDS.is_file() else []) if w and w[0] != "#")]).encode(),
                 re.IGNORECASE)


def say(text: str) -> None:
    print(text, flush=True)


def python() -> None:
    py = OUT / "python"
    py.mkdir(parents=True)
    for name in ("python.exe", "pythonw.exe", "python3.dll", "python312.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        shutil.copy2(BASE / name, py / name)
    for name in SYSTEM_DLLS:
        shutil.copy2(Path(os.environ["SystemRoot"]) / "System32" / name, py / name)
    tk = ("tcl86t.dll", "tk86t.dll", "_tkinter.pyd", "zlib1.dll", "_test*.pyd", "_ctypes_test.pyd", "*.ico")
    shutil.copytree(BASE / "DLLs", py / "DLLs", ignore=shutil.ignore_patterns("__pycache__", *tk))
    shutil.copytree(BASE / "Lib", py / "Lib", ignore=lambda d, names: [n for n in names if n == "__pycache__" or Path(d) == BASE / "Lib" and n in
                    ("site-packages", "test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "turtle.py")])
    # the search path is written down, so nothing installed elsewhere on the computer can get in the way
    (py / "python312._pth").write_text("Lib\nDLLs\nLib\\site-packages\n..\\engine\nimport site\n")


def packages() -> list[md.Distribution]:
    to, shipped = OUT / "python" / "Lib" / "site-packages", []
    to.mkdir()
    for d in md.distributions(path=[str(SITE)]):
        if re.sub(r"[-_.]+", "-", d.metadata["Name"]).lower() in SKIP:
            continue
        shipped.append(d)
        for f in d.files or []:
            src = Path(d.locate_file(f)).resolve()
            if SITE in src.parents and src.suffix != ".pyc" and src.is_file():
                dst = to / src.relative_to(SITE)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
    for wheel in sorted((CACHE / "wheels").glob("torch*.whl")):
        with zipfile.ZipFile(wheel) as z:
            z.extractall(to)
    shipped += [d for d in md.distributions(path=[str(to)]) if d.metadata["Name"] in ("torch", "torchaudio")]
    for p in [to / "torch" / "include", to / "torch" / "test", to / "torch" / "share", *to.glob("*/tests"), *to.glob("sklearn/**/tests"),
              *to.glob("scipy/**/tests"), *to.glob("sympy/**/tests"), *to.glob("networkx/**/tests")]:
        if p.is_dir() and p.parent.name != "numpy":       # numpy.testing needs numpy's own
            shutil.rmtree(p)
    for pattern in ("torch/lib/*.lib", "torch/bin/*.exe", "**/*.pdb"):
        for p in to.glob(pattern):
            p.unlink()
    return shipped


def the_rest() -> None:
    shutil.copytree(ROOT / "engine", OUT / "engine", ignore=NO_PYC)
    shutil.copytree(ROOT / "ui", OUT / "ui")
    (OUT / "tools").mkdir()
    shutil.copy2(ROOT / "tools" / "launch.pyw", OUT / "tools")
    models = OUT / "models"
    for name in get_models.FILES:
        src = get_models.have(name)
        if src is None:
            sys.exit(f"Stopped: no {name}. Run tools\\get_models.py first.")
        (models / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, models / name)
    (OUT / "bin").mkdir()
    (OUT / "licenses" / "ffmpeg").mkdir(parents=True)
    with zipfile.ZipFile(next((CACHE / "ffmpeg").glob("*.zip"))) as z:
        for n in z.namelist():
            to = {"ffmpeg.exe": "bin", "ffprobe.exe": "bin", "LICENSE": "licenses/ffmpeg", "README.txt": "licenses/ffmpeg"}.get(n.rsplit("/", 1)[-1])
            if to and n.count("/") <= 2:
                (OUT / to / n.rsplit("/", 1)[-1]).write_bytes(z.read(n))


def licences(shipped: list[md.Distribution]) -> None:
    """The notices, and every package with its licence (the licence texts themselves are in each one's .dist-info)."""
    shutil.copy2(ROOT / "THIRD_PARTY_NOTICES.md", OUT / "licenses" / "THIRD_PARTY_NOTICES.md")
    shutil.copy2(ROOT / "LICENSE", OUT / "licenses" / "MixClip-LICENSE.txt")
    for p in (HERE / "licenses").iterdir():
        shutil.copy2(p, OUT / "licenses")
    rows = []
    for d in sorted(shipped, key=lambda d: d.metadata["Name"].lower()):
        m = d.metadata
        what = m.get("License-Expression") or ", ".join(c.split(" :: ")[-1] for c in m.get_all("Classifier") or [] if c.startswith("License ::")) \
            or (m.get("License") or "").strip().splitlines()[0:1] or "see its licence file"
        text = any(re.search(r"licen[cs]e|copying|notice", str(f).rsplit("/", 1)[-1], re.IGNORECASE) for f in d.files or [])
        page = m.get("Home-page") or next((u.split(", ", 1)[-1] for u in m.get_all("Project-URL") or []), "")
        rows.append(f"{m['Name']} {d.version}: {what if isinstance(what, str) else what[0]}{'' if text else ' (its text is in this folder)'}  {page}")
    (OUT / "licenses" / "PACKAGES.txt").write_text("The Python packages inside MixClip, each with its licence. The licence texts are in\n"
        "python\\Lib\\site-packages\\<package>.dist-info.\n\n" + "\n".join(rows) + "\n", encoding="utf-8")


def check() -> None:
    """Nothing personal may go out: not in MixClip's own files, and nobody's user folder anywhere."""
    who = Path.home().name.encode()
    bad = []
    for p in OUT.rglob("*"):
        if not p.is_file():
            continue
        own = p.relative_to(OUT).parts[0] in ("engine", "ui", "tools", "licenses")
        data = p.read_bytes()
        if re.search(rb"[\\/]" + re.escape(who) + rb"[\\/]", data, re.IGNORECASE) or own and p.suffix not in (".ttf", ".otf", ".png", ".ico") and OWN.search(data):
            bad.append(str(p.relative_to(OUT)))
    if bad:
        sys.exit("Stopped: something personal is in " + ", ".join(bad[:20]))


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)                                 # only ever this script's own output
    say("Python..."); python()
    say("Packages..."); shipped = packages()
    say("The app, FFmpeg and the models..."); the_rest(); licences(shipped)
    say("Compiling..."); compileall.compile_dir(OUT, quiet=2, stripdir=str(OUT.parent), workers=0, invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
    say("Checking for anything personal..."); check()
    files = [p for p in OUT.rglob("*") if p.is_file()]
    longest = max(len(str(p.relative_to(OUT))) for p in files)
    say(f"Ready: {OUT}\n{len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.0f} MB, longest path inside {longest}")
    # it has to start on its own and load all three models, with nothing from this computer's Python
    code = ("import sys, torch, torchaudio, numpy, scipy, sklearn, librosa, cv2, shazamio_core, webview, "
            "mixclip.paths as p, mixclip.captions as c, mixclip.beats as b, mixclip.people as m; c._model(); b._load('cpu'); m.PoseModel(); print(sys.version.split()[0], torch.__version__, p.ROOT); assert all('MixClip' in x for x in sys.path), sys.path")
    subprocess.run([str(OUT / "python" / "python.exe"), "-c", code], check=True, cwd=os.environ["SystemRoot"],
                   env={k: os.environ[k] for k in ("SystemRoot", "TEMP", "LOCALAPPDATA", "USERPROFILE")} | {"PATH": os.environ["SystemRoot"] + r"\System32"})


if __name__ == "__main__":
    main()

"""Every test gets a data folder of its own: never the real one (settings, sets, logos, own fonts)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def own_data_folder(tmp_path_factory, monkeypatch):
    folder = tmp_path_factory.mktemp("appdata") / "MixClip"
    monkeypatch.setenv("MIXCLIP_DATA", str(folder))
    return folder


@pytest.fixture(scope="session")
def house_shelf():
    """Puts a shelf with one logo, called House, in a folder."""
    def put(folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(__file__).parent / "data" / "logo.png", folder / "house.png")
        (folder / "logos.json").write_text(json.dumps([{"id": "house", "name": "House", "w": 899, "h": 643}]))
        return folder
    return put


@pytest.fixture(scope="session")
def speech(tmp_path_factory):
    """A spoken sentence, said by Windows' own voice."""
    wav = tmp_path_factory.mktemp("speech") / "speech.wav"
    subprocess.run(["powershell", "-NoProfile", "-Command", "Add-Type -AssemblyName System.Speech; "
                    "$v = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
                    f"$v.SetOutputToWaveFile('{wav}'); $v.Speak('Mix Club live at the Basement. Watch this drop, it goes crazy.'); $v.Dispose()"], check=True)
    return wav

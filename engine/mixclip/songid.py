"""Song names: Shazam's guess for one 12 s snippet every 30 s (moved here from experiments/songid_probe.py).

The fingerprint is made on this computer (shazamio_core); only the fingerprint is sent to Shazam's recognise endpoint,
the same unofficial one ShazamIO uses. shazamio's own HTTP client hung on this machine, so a plain request posts it.
A song name is "Shazam says": a lead for a person to check, never a credit (a design decision).
Writes nothing itself: prepare.py saves the rows as the job's songid.json.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Callable

import soundfile as sf

WIN, STEP, PAUSE = 12, 30, 3.0
LOST = 3      # this many snippets in a row with no connection: there is no internet, stop asking
URL = ("https://amp.shazam.com/discovery/v5/en-US/US/iphone/-/tag/{}/{}?sync=true&webv3=true&sampling=true&connected="
       "&shazamapiversion=v3&sharehub=true&hubv5minorversion=v5.1&hidelb=true&video=v3")
UA = "Shazam/3685 CFNetwork/1197 Darwin/20.0.0"


def request_body(uri: str, samplems: int) -> bytes:
    # no real timezone or place: Shazam doesn't need to know where anyone is
    return json.dumps({"timezone": "UTC", "signature": {"uri": uri, "samplems": samplems},
                       "timestamp": int(time.time() * 1000), "context": {}, "geolocation": {}}).encode()


def shazam_lookup(snippet: Path) -> dict:
    from shazamio_core import Recognizer, SearchParams

    async def fingerprint():
        return await Recognizer(segment_duration_seconds=WIN).recognize_path(
            value=str(snippet), options=SearchParams(segment_duration_seconds=WIN))
    sig = asyncio.run(fingerprint())
    req = urllib.request.Request(URL.format(str(uuid.uuid4()).upper(), str(uuid.uuid4()).upper()),
                                 data=request_body(sig.signature.uri, sig.signature.samples),
                                 headers={"Content-Type": "application/json", "User-Agent": UA})
    lost = None
    for attempt in range(4):
        try:
            return json.loads(urllib.request.urlopen(req, timeout=20).read())
        except urllib.error.HTTPError as e:
            lost = None
            time.sleep(30 * (attempt + 1) if e.code == 429 else 5)
        except OSError as e:          # no connection (URLError and timeouts are OSErrors)
            lost = e
            time.sleep(5)
        except ValueError:
            lost = None
            time.sleep(5)
    if lost is not None:
        raise ConnectionError(str(lost))
    return {}


def identify(wav: Path, lookup: Callable[[Path], dict] = shazam_lookup, pause: float = PAUSE,
             on_progress: Callable[[float], None] | None = None,
             should_cancel: Callable[[], bool] = lambda: False) -> list[dict] | None:
    """One row per snippet: {t, artist, title, ...}; None if stopped part way. ConnectionError when Shazam can't be
    reached: nothing is saved then, so the songs are named the next time the set is got ready."""
    info = sf.info(str(wav))
    sr, dur = info.samplerate, info.frames / info.samplerate
    starts = [t for t in range(0, int(dur), STEP) if t + WIN <= dur]
    rows, lost = [], 0
    fd, tmp = tempfile.mkstemp(prefix="mixclip-snip-", suffix=".wav")
    os.close(fd)
    try:
        for i, t in enumerate(starts):
            if should_cancel():
                return None
            d, _ = sf.read(str(wav), start=int(t * sr), frames=int(WIN * sr), dtype="int16")
            sf.write(tmp, d, sr, subtype="PCM_16")
            try:
                res, lost = lookup(Path(tmp)) or {}, 0
            except ConnectionError as e:
                res, lost = {}, lost + 1
                if lost >= LOST:
                    raise ConnectionError("couldn't reach Shazam: is the internet on? Add the video again later to name "
                                          "its songs") from e
            tr = res.get("track") or {}
            m = (res.get("matches") or [{}])[0]
            rows.append({"t": t, "artist": tr.get("subtitle"), "title": tr.get("title"), "shazam_key": tr.get("key"),
                         "offset": m.get("offset"), "timeskew": m.get("timeskew"),
                         "frequencyskew": m.get("frequencyskew")})
            if on_progress:
                on_progress((i + 1) / len(starts))
            if pause and i + 1 < len(starts):
                time.sleep(pause)
    finally:
        os.unlink(tmp)
    return rows

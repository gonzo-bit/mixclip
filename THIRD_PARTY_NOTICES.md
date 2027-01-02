# Third-party notices

MixClip is built on other people's work. In an installed copy, this file and the licence texts are in `licenses\`, and
`licenses\PACKAGES.txt` lists every Python package inside it with its licence.

## Video: FFmpeg

`bin\ffmpeg.exe` and `bin\ffprobe.exe` are FFmpeg 9.0.2, the "essentials" build from https://www.gyan.dev/ffmpeg/builds
(https://github.com/GyanD/codexffmpeg/releases/tag/9.0.2), passed on unchanged under the GNU General Public License,
version 3 (`licenses\ffmpeg\LICENSE`). MixClip runs them as separate programs. The source code is at
https://github.com/FFmpeg/FFmpeg, tag n9.0.2, and `licenses\ffmpeg\README.txt` lists the libraries in the build with
their versions and sources.

The Mac app has FFmpeg 9.1 instead (`bin/ffmpeg` and `bin/ffprobe`), the static build for Apple chips from
https://ffmpeg.martin-riedl.de, passed on unchanged under the same licence. Its source is at the same place, tag n9.1, and
`licenses/ffmpeg/README.txt` lists the libraries in it. Its window uses PyObjC (MIT) in place of pythonnet, and its Python is the
python-build-standalone build (https://github.com/astral-sh/python-build-standalone).

## Models

| Model | What it does here | Licence |
|---|---|---|
| beat_this `final0` (CPJKU; Foscarin, Schlüter, Widmer) | finds the beats | MIT |
| RTMO-m, `body7` (OpenMMLab's MMPose), run with rtmlib | finds the people in the picture | Apache 2.0 (`RTMO-model-Apache-2.0.txt`) |
| Whisper small (OpenAI), converted by SYSTRAN for faster-whisper | turns a recorded voice into captions | MIT (`Whisper-model-MIT.txt`) |

All three run on the computer itself; nothing is sent anywhere. The beat and people models were trained on collections
of music and pictures that have terms of their own.

## Python and its packages

Python 3.12 (PSF License, `python\LICENSE.txt`) and the packages in `licenses\PACKAGES.txt`. The large ones: PyTorch and
torchaudio (BSD 3-Clause), NumPy, SciPy and scikit-learn (BSD 3-Clause), librosa (ISC), Numba and llvmlite (BSD
2-Clause), OpenCV (Apache 2.0; its own FFmpeg library LGPL 2.1), ONNX Runtime (MIT), CTranslate2 and faster-whisper (MIT),
soundfile (BSD 3-Clause, with libsndfile, LGPL 2.1),
soxr (LGPL 2.1), shazamio_core (MIT), pywebview (BSD 3-Clause) and pythonnet (MIT). The LGPL libraries are separate DLL
files that can be replaced.

Microsoft's C++ runtime files (`python\msvcp140.dll` and the others beside it) are passed on under the Visual Studio
redistributable terms.

CTranslate2, tokenizers, flatbuffers and proxy_tools don't carry their licence text in their packages, so it is in
`licenses\`.

## Fonts

| Files | Licence |
|---|---|
| The screen: `ui\fonts\` Instrument Sans, Azeret Mono, Syne | SIL Open Font License 1.1 |
| Captions and words: `ui\fonts\captions\` Russo One, Anton, Bebas Neue, Khand, Poppins, Krona One, Archivo Black, Lilita One, Saira Stencil One, Silkscreen, Knewave, Caveat Brush, Abril Fatface | SIL Open Font License 1.1 (`OFL-<font>.txt` beside each one) |

From Google Fonts (https://github.com/google/fonts), unchanged. They may be used in videos and passed on with software, but
not sold on their own. Fonts a person adds in their own data folder are theirs, under their own licences.

## Song names

Song names come from Shazam, asked the way the ShazamIO project (MIT) does. MixClip isn't connected to or endorsed by
Shazam or Apple.

## Code

The way clips are exported follows BridgeClip's rendering service (https://github.com/bridge-mind/bridgeclip, MIT,
Copyright (c) 2026 BridgeMind LLC). The code here is new.

The waveform drawing and the slider in `ui\app.js` come from another app by the same author.

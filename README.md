<p align="center"><img src="docs/assets/icon.png" width="88" alt=""></p>
<h1 align="center">MixClip</h1>
<p align="center">Finds the drops, transitions and stops in a filmed DJ set, and cuts vertical clips that start and end on the bar.</p>
<p align="center">
  <a href="https://github.com/gonzo-bit/mixclip/releases/latest"><b>Download for Windows</b></a> ·
  <a href="https://github.com/aa-phan/mixclip/releases/download/v1.1.1-mac/MixClip-1.1.1-mac.dmg"><b>Download for Mac</b></a> ·
  <a href="https://gonzo-bit.github.io/mixclip/">Website</a> ·
  <a href="https://github.com/gonzo-bit/mixclip/issues">Report a problem</a>
</p>

![MixClip's main screen: the set's waveform, the list of moments, and one vertical clip with Skip, Adjust and Keep](docs/assets/focus.webp)

Give it a video of a set. It finds the drops, the transitions between songs, the stops and the moments the crowd goes off, and each one
is already a vertical clip with its build-up in front. You keep the good ones, skip the rest, and export them for
Reels, TikTok and Shorts. Free, no account, and your video never leaves your computer.

## What it does

- **Finds the moments.** Drops and stops from the bass, transitions (MixClip calls them blends) from the sound and the song names, crowd moments from
  raised hands in the picture.
- **Cuts on the bar.** Every clip starts and ends on a bar line, and you make it longer or shorter a bar at a time.
- **Makes it vertical.** Drag the 9:16 box where you want it, or let it follow the DJ.
- **Fills the frame your way.** Each clip can be full screen, the whole picture, or a wider piece of it, over a blurred copy
  of itself or plain black.
- **Lets you make your own.** Click anywhere on the waveform for a new clip on the nearest bar.
- **Finishes the clip.** Your logo, a line of text, a voiceover, and captions made from your voice. 13 fonts, or add yours.
- **Exports properly.** From the original video, with matched loudness and short fades. 1080 × 1920 or 720 × 1280.

| Frame the DJ | Add words and captions |
|---|---|
| ![The Adjust screen, with a vertical box over the DJ](docs/assets/adjust.webp) | ![A clip with a line of text at the top and a caption](docs/assets/finish.webp) |

## Install

1. Download `MixClip-Setup-1.1.1.exe` from the [latest release](https://github.com/gonzo-bit/mixclip/releases/latest) (about 900 MB) and open it.
2. Windows will warn that it doesn't know the publisher, because the app isn't signed. Choose **More info**, then
   **Run anyway**. The release page lists the file's SHA-256 if you want to check it.
3. Open MixClip and drop in a video.

**You need** Windows 11 (64-bit), 2.3 GB for the app and about 2 GB for each hour of video. Windows 10 may work but
hasn't been tried.

### On a Mac with an Apple chip

1. Download [`MixClip-1.1.1-mac.dmg`](https://github.com/aa-phan/mixclip/releases/download/v1.1.1-mac/MixClip-1.1.1-mac.dmg) (934 MB), open it, and drag MixClip onto Applications.
2. Open MixClip. The Mac will block it the first time, because the app isn't signed. Go to System Settings, **Privacy & Security**,
   scroll down and choose **Open Anyway**.
3. Drop in a video.

It needs macOS 15 and 1.9 GB for the app. Everything is inside it, so there's nothing else to install.

## Use it

1. **Add a set.** Drop the video on the window. MixClip gets it ready by itself: the beats, the song names, the people,
   the moments. You can start going through the clips as soon as they appear.
2. **Go through the clips.** <kbd>K</kbd> keep, <kbd>S</kbd> skip, <kbd>A</kbd> adjust, <kbd>I</kbd> make a new one, <kbd>Z</kbd> undo, <kbd>?</kbd> every key.
3. **Finish them** if you want: logo, words, voice, captions. **Picture · this clip** sets how the picture fills the frame:
   **Full screen**, **Whole** or **Wider**, with **Blur** or **Black** behind it. **Use on all kept clips** copies the choice
   to the rest.
4. **Export kept.** The clips land in one folder, named like `Friday Set - Clip 01 - Drop.mp4`.

It works best when the video carries the mixer's own recording. The drops are found from the bass, so a phone recording
from the crowd may find fewer.

## How fast it is

Measured on one laptop (Ryzen processor, NVIDIA graphics), so yours will differ.

| | NVIDIA card | AMD or Intel card | No graphics card |
|---|---|---|---|
| Finding the beats, 66-minute set | 85 s | 85 s (processor) | 85 s |
| Finding the people, per hour of video | about 4 min | not measured | about 30 min (estimate) |
| Exporting a 14-second clip with everything on it | 5 s | 20 s (processor) | 20 s |

Finding the people runs in the background while you work.

## Privacy

Everything runs on your computer, the speech recognition included. One thing goes online: to name the songs, MixClip
makes short sound fingerprints and asks Shazam about them, the unofficial way the
[ShazamIO](https://github.com/shazamio/ShazamIO) project does. No video, sound or location is sent. You can turn it off in
Settings. MixClip isn't connected to Shazam or Apple.

Your settings, logos and list of sets are in `%LOCALAPPDATA%\MixClip`. To add your own caption fonts, put `.ttf` or
`.otf` files in its `fonts` folder.

## Run it from source

You need Python 3.12, [FFmpeg](https://ffmpeg.org/download.html) on your PATH, and Windows.

```powershell
git clone https://github.com/gonzo-bit/mixclip.git
cd mixclip
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python tools\get_models.py
.venv\Scripts\pythonw tools\launch.pyw
```

`get_models.py` downloads the three models (about 650 MB) and checks each against a known checksum. With an NVIDIA card,
PyTorch's CUDA version makes finding the beats about six times faster; see [pytorch.org](https://pytorch.org/get-started/locally/).

### From source on a Mac

You need a Mac with an Apple chip, and [Homebrew](https://brew.sh). Homebrew's plain `ffmpeg` can't convert an iPhone's HDR video or
draw words, so get `ffmpeg-full`; MixClip finds it by itself.

```sh
brew install python@3.12 ffmpeg-full
git clone https://github.com/gonzo-bit/mixclip.git
cd mixclip
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python tools/get_models.py
.venv/bin/python tools/launch.pyw
```

To make the Mac app, run `packaging/build-mac.sh`. It gives `dist/MixClip-<version>-mac.dmg` (about 930 MB): open it and drag
MixClip onto Applications. The app has everything inside it, Python and FFmpeg included, and needs macOS 15. Settings, logos and the list of sets are in
`~/Library/Application Support/MixClip`.

<details>
<summary><b>Tests, the installer, and where things are</b></summary>

```powershell
.venv\Scripts\python -m pytest
```

The screen's own tests need [Node.js](https://nodejs.org).

To build the installer, get the files listed in `packaging\cache-README.md`, then run `packaging\build.py` and compile
`packaging\MixClip.iss` with [Inno Setup 6](https://jrsoftware.org/isinfo.php).

| Folder | What's in it |
|---|---|
| `engine\mixclip\` | The engine (Python): beats, moments, people, song names, export, and a small local web server |
| `ui\` | The screen: plain HTML, CSS and JavaScript, no build step |
| `tools\` | The launcher, the icon, the model downloads |
| `packaging\` | The installer |
| `tests\` | Tests, most of them on sound and video made on the spot |

</details>

## Let an AI model make clips

MixClip has a connector (an MCP server) for AI apps on your computer, such as Claude or Codex. The AI can look at your sets,
make clips, choose how the picture fills the frame, preview them and export them. Its clips appear in your list as **AI PICK**, and keeping or skipping them stays
your choice: it can't change a clip you've decided on, delete anything or post. MixClip sends nothing online for this, but the
AI app sees the frames it asks for. From source, add this to your AI app's MCP settings, with your own folder:

```json
{
  "mcpServers": {
    "mixclip": {
      "command": "C:\\path\\to\\mixclip\\.venv\\Scripts\\python.exe",
      "args": ["-m", "mixclip", "mcp"],
      "env": { "PYTHONPATH": "C:\\path\\to\\mixclip\\engine" }
    }
  }
}
```

With the installed app instead, `command` is `python\python.exe` inside MixClip's folder (`%LOCALAPPDATA%\Programs\MixClip`),
written out in full, and the `env` line isn't needed.

While the AI app is open, its connector counts as MixClip running. Quit the AI app before you update or remove MixClip.

## Good to know

- Windows, and Macs with an Apple chip. There's no version for Intel Macs.
- Song names are Shazam's best guess. Remixes and unreleased tracks are often wrong or missing.
- Fast export only uses NVIDIA cards so far. Others export on the processor.
- The music in your clips belongs to the people who made it. Check the rules of wherever you post.

## Thanks

MixClip stands on [beat_this](https://github.com/CPJKU/beat_this) (beats), [RTMO](https://github.com/open-mmlab/mmpose) and
[rtmlib](https://github.com/Tau-J/rtmlib) (people), [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (captions),
[FFmpeg](https://ffmpeg.org) (video), [pywebview](https://pywebview.flowrl.com) (the window) and fonts from Google Fonts.
The footage in the pictures is by Yan Krukau, from
[Pexels](https://www.pexels.com/@yankrukov/). The full list, with licenses, is in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## License

[MIT](LICENSE). The installer also contains other people's software under their own licenses, FFmpeg's GPL among them.

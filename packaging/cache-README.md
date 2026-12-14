# What the installer build needs

Put these in `packaging\cache\` (not in git):

- `wheels\`: `torch-2.15.0+cpu` and `torchaudio-2.11.1+cpu` for Python 3.12 on Windows, from https://download.pytorch.org/whl/cpu
- `ffmpeg\`: `ffmpeg-9.0.2-essentials_build.zip`, from https://github.com/GyanD/codexffmpeg/releases

The models come from `tools\get_models.py`.

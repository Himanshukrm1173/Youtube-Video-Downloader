# CC Audio Downloader

CC Audio Downloader is a personal Streamlit app for saving audio from Creative Commons YouTube videos. Paste a video URL, check its license, and choose the original audio or a 64, 128, or 320 kbps MP3.

The app allows a download only if YouTube's license field explicitly says Creative Commons. A standard, missing, or unknown license blocks the file. This keeps downloads limited to videos whose creators enabled reuse. The app checks the current license again before transferring any audio and gives you attribution to copy. [YouTube license types](https://support.google.com/youtube/answer/2797468)

**Screenshots** · Add a screenshot of the license check and download controls here.

## Local setup

Use Python 3.11 or newer to get current Streamlit and yt-dlp releases. The source uses Python 3.10 syntax, but pip on Python 3.10 can only install older releases, which may stop working with YouTube. The requirements include yt-dlp's official YouTube support and Deno extras on supported desktop and cloud platforms.

Install FFmpeg for MP3 conversion. Both `ffmpeg` and `ffprobe` should be on your `PATH`.

| OS | Install FFmpeg |
| --- | --- |
| Windows | `winget install --id Gyan.FFmpeg -e`, then reopen PowerShell |
| macOS | `brew install ffmpeg` |
| Ubuntu or Debian | `sudo apt install ffmpeg` |
| Fedora | `sudo dnf install ffmpeg-free` |

Check with `ffmpeg -version` and `ffprobe -version`. Original audio keeps its source format. If YouTube has no M4A stream, the file keeps its original extension and MIME type.

### macOS or Linux

```sh
git clone https://github.com/Himanshukrm1173/Youtube-Video-Downloader.git
cd Youtube-Video-Downloader
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
streamlit run app.py
```

### Windows PowerShell

```powershell
git clone https://github.com/Himanshukrm1173/Youtube-Video-Downloader.git
cd Youtube-Video-Downloader
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\streamlit.exe run app.py
```

For optional local password protection, set `APP_PASSWORD` to a private string in `.streamlit/secrets.toml`. The file is ignored by Git. A session can prepare up to ten downloads per hour. The app accepts a single video up to 60 minutes long.

## Tests

Update yt-dlp, then run the offline suite and the opt-in live suite. FFmpeg and ffprobe are needed for the live MP3 checks.

```sh
python -m pip install -U "yt-dlp[default,deno]"
python -m pytest -m "not live"
RUN_LIVE=1 python -m pytest -m live -v -rx
```

In PowerShell, set `$env:RUN_LIVE = '1'` on its own line before running the live command. The live tests use Justin Bieber's official “Sorry” for the block check and Marcelo Fernandez Music's “1 Minute Soft Piano Music” for the download checks. A YouTube IP or bot block is reported as `XFAIL` with the reason `BLOCKED BY YOUTUBE (IP/bot check)`.

## Deploy on Streamlit Community Cloud

1. Create an app in Streamlit Community Cloud and select this GitHub repo, branch `main`, and entry point `app.py`.
2. In **Advanced settings**, select Python 3.13 or another supported Python version of at least 3.11. Streamlit installs the Python dependencies from `requirements.txt` and FFmpeg from `packages.txt`.
3. For optional password protection, add `APP_PASSWORD` to the app's **Secrets** as a private TOML string. Deploy, then check that the app starts and can fetch the license for the test track.

[Deploy an app](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Community Cloud secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

## Known limitations

- YouTube can block cloud servers, including Streamlit Community Cloud, with an IP or bot check. If this happens, try the app on a laptop or old PC on your home network. An Android phone using Termux is another option if the Python dependencies, Deno, and FFmpeg are available for that setup. A Cloudflare Tunnel can optionally expose the locally running **Streamlit UI** for remote access.
- A reuse statement in a description cannot substitute for the YouTube license field. If YouTube does not supply the field, downloads stay blocked.
- The password gate and preparation limit are per session. Prepared audio is stored in server memory while it is offered for download, so larger files and multiple sessions use more memory.

## License and use

The project code is released under the [MIT License](LICENSE). This app is for personal use, accepts only Creative Commons videos, and is independent of YouTube. Follow the video's license terms and give attribution when you reuse the audio.

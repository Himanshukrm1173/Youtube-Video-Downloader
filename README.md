# YouTube Audio Downloader

- [Open the phone app](https://himanshukrm1173.github.io/Youtube-Video-Downloader/) while the host Mac is awake, online and signed in. Bookmark this GitHub Pages link. The bookmark checks the fixed ngrok address and the current Cloudflare address. If it cannot verify either route, it stays open and retries. Select **Open ngrok directly** to open a new tab, then choose **Visit Site** if prompted. For a blank screen, go back and select **try Cloudflare instead**.
- [Direct ngrok link](https://bronze-reason-eggnog.ngrok-free.dev/). If ngrok shows its first-visit screen, choose **Visit Site**.
- [Streamlit Community Cloud app](https://anadownloader.streamlit.app/)

YouTube Audio Downloader is a personal Streamlit app for saving audio from publicly accessible YouTube videos. Paste a video URL and select Original audio, MP3, M4A (AAC), Opus, FLAC, or WAV.

The app displays the reported license and provides attribution to copy. Only save audio you have permission to download. A video being publicly accessible does not establish permission to reuse it. [YouTube license types](https://support.google.com/youtube/answer/2797468)

**Screenshots** · Add a screenshot of the video details and download controls here.

## Local setup

Use Python 3.11 or newer to get current Streamlit and yt-dlp releases. The source uses Python 3.10 syntax, but pip on Python 3.10 can only install older releases, which may stop working with YouTube. The requirements include yt-dlp's official YouTube support and Deno extras on supported desktop and cloud platforms.

Install FFmpeg for format conversion. Both `ffmpeg` and `ffprobe` should be on your `PATH`.

| OS | Install FFmpeg |
| --- | --- |
| Windows | `winget install --id Gyan.FFmpeg -e`, then reopen PowerShell |
| macOS | `brew install ffmpeg` |
| Ubuntu or Debian | `sudo apt install ffmpeg` |
| Fedora | `sudo dnf install ffmpeg-free` |

Check with `ffmpeg -version` and `ffprobe -version`. Original audio preserves the source stream and its file type. MP3 offers 64, 96, 128, 160, 192, 224, 256, and 320 kbps. WAV and FLAC preserve the available source quality and can require more memory during download preparation.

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

Run the phone bookmark tests offline with Node.js 20 or newer. They simulate browser requests, image events, navigation and timers. No tunnels or npm packages are needed.

```sh
node --test tests/phone-link.test.mjs
```

Update yt-dlp, then run the offline suite and the opt-in live suite. FFmpeg and ffprobe are needed for the live MP3 checks.

```sh
python -m pip install -U "yt-dlp[default,deno]"
python -m pytest -m "not live"
RUN_LIVE=1 python -m pytest -m live -v -rx
```

In PowerShell, set `$env:RUN_LIVE = '1'` on its own line before running the live command. The live tests read metadata for Justin Bieber's official “Sorry” and use Marcelo Fernandez Music's “1 Minute Soft Piano Music” for all audio downloads. A YouTube IP or bot block is reported as `XFAIL` with the reason `BLOCKED BY YOUTUBE (IP/bot check)`.

## Deploy on Streamlit Community Cloud

1. Create an app in Streamlit Community Cloud and select this GitHub repo, branch `main`, and entry point `app.py`.
2. In **Advanced settings**, select Python 3.13 or another supported Python version of at least 3.11. Streamlit installs the Python dependencies from `requirements.txt` and FFmpeg from `packages.txt`.
3. For optional password protection, add `APP_PASSWORD` to the app's **Secrets** as a private TOML string. Deploy, then check that the app starts and can fetch the license for the test track.

[Deploy an app](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy) · [Community Cloud secrets](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)

## Known limitations

- YouTube can block cloud servers, including Streamlit Community Cloud, with an IP or bot check. If this happens, try the app on a laptop or old PC on your home network. An Android phone using Termux is another option if the Python dependencies, Deno, and FFmpeg are available for that setup. A Cloudflare Tunnel can optionally expose the locally running **Streamlit UI** for remote access.
- The app needs a publicly accessible video with an audio-only stream. Private, restricted, unavailable, or currently live videos are unsupported.
- The password gate and preparation limit are per session. Prepared audio is stored in server memory while it is offered for download, so larger files and multiple sessions use more memory.

## License and use

The project code is released under the [MIT License](LICENSE). This app is for personal use and is independent of YouTube. Follow YouTube’s terms and the video's license. Give attribution if the license requires it.

## Phone access on the host Mac

A local macOS login service starts a Cloudflare Quick Tunnel to the password-protected app on loopback port 8503. It checks the public app and verifies the password prompt and unlock flow before publishing the new HTTPS address in `route.json` on the separate `phone-link` branch. The GitHub Pages site in `docs/` reads that address. The login service and credentials stay on the host Mac. Cloning the repository alone does not enable remote access.

After login or a connection change, allow a few minutes for the new address to resolve, then reopen the bookmarked link. If you see a connection error, reopen the bookmark instead of refreshing an old Cloudflare address. A sleeping Mac, network restrictions, GitHub API limits or a tunnel outage can interrupt access. Cloudflare provides [Quick Tunnels](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/) for testing with no uptime guarantee.

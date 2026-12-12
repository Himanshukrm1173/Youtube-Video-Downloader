"""Streamlit interface for YouTube Audio Downloader."""

import hmac
import logging
import time
from dataclasses import dataclass

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from downloader import (
    MAX_DURATION_MIN,
    MP3_BITRATES,
    DownloadError,
    VideoInfo,
    cleanup,
    download_audio,
    fetch_info,
    sweep_stale_downloads,
)

LOGGER = logging.getLogger(__name__)
DOWNLOAD_LIMIT = 10
DOWNLOAD_WINDOW_SECONDS = 3600
FORMATS = {
    "m4a": "Original audio (no conversion)",
    "mp3": "MP3",
    "aac": "M4A (AAC)",
    "opus": "Opus",
    "flac": "FLAC",
    "wav": "WAV",
}
TITLE = "YouTube Audio Downloader"


@dataclass(frozen=True)
class PreparedAudio:
    """Audio ready to serve from memory after temporary files have been removed."""

    content: bytes
    filename: str
    mime: str
    size_bytes: int
    video: VideoInfo


@st.cache_resource(show_spinner=False)
def _startup() -> bool:
    sweep_stale_downloads()
    return True


def _access_granted() -> bool:
    try:
        password = st.secrets.get("APP_PASSWORD")
    except StreamlitSecretNotFoundError:
        return True
    if password is None or st.session_state.get("authorized", False):
        return True
    if not isinstance(password, str) or not password:
        st.error("Set APP_PASSWORD to a nonempty string in Streamlit secrets.")
        return False

    st.title(TITLE)
    with st.form("access_gate"):
        entered = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Unlock", type="primary")
    if submitted:
        if hmac.compare_digest(entered.encode(), password.encode()):
            st.session_state.authorized = True
            st.rerun()
        st.error("That password is incorrect.")
    return False


def _clear_audio() -> None:
    st.session_state.pop("prepared_audio", None)


def _clear_video() -> None:
    _clear_audio()
    st.session_state.pop("video", None)
    st.session_state.pop("audio_format", None)
    st.session_state.pop("bitrate", None)


def _show_video(video: VideoInfo) -> None:
    with st.container(border=True):
        if video.thumbnail:
            st.image(video.thumbnail, width=360)
        st.text(video.title)
        minutes, seconds = divmod(int(video.duration_seconds or 0), 60)
        st.text(f"{video.uploader} · {minutes:02d}:{seconds:02d}")

        if video.is_cc:
            st.markdown(":green-badge[Creative Commons]")
        st.text(f"License: {video.license or 'Not reported by YouTube'}")


def _prepare_audio(video: VideoInfo, mode: str, bitrate: int | None) -> PreparedAudio:
    now = time.monotonic()
    recent = [timestamp for timestamp in st.session_state.get("downloads", [])
              if now - timestamp < DOWNLOAD_WINDOW_SECONDS]
    if len(recent) >= DOWNLOAD_LIMIT:
        raise DownloadError(f"You can prepare up to {DOWNLOAD_LIMIT} downloads per hour. Try again later.")

    with st.spinner("Preparing audio…"):
        result = download_audio(video.webpage_url, mode, bitrate)
        try:
            content = result.path.read_bytes()
        finally:
            cleanup(result.path)
    st.session_state.downloads = [*recent, time.monotonic()]
    return PreparedAudio(content, result.filename, result.mime, result.size_bytes, result.video)


def _show_audio_options(video: VideoInfo) -> None:
    mode = st.selectbox("Audio format", list(FORMATS), index=1, format_func=FORMATS.__getitem__,
                        key="audio_format", on_change=_clear_audio)
    bitrate = None
    if mode == "mp3":
        bitrate = st.selectbox("MP3 bitrate", MP3_BITRATES, index=MP3_BITRATES.index(128),
                               format_func=lambda value: f"{value} kbps", key="bitrate", on_change=_clear_audio)
        if bitrate == 128:
            st.markdown(":green-badge[Recommended] Best balance of size and quality for most songs.")
        elif bitrate > 128:
            st.caption("A higher bitrate cannot restore detail lost in the source.")
    elif mode in {"flac", "wav"}:
        st.caption("These formats usually create larger files and preserve the quality of the available source.")

    if st.button("Prepare download", type="primary"):
        _clear_audio()
        st.session_state.prepared_audio = _prepare_audio(video, mode, bitrate)

    audio = st.session_state.get("prepared_audio")
    if audio is None:
        return
    st.download_button("Download audio", data=audio.content, file_name=audio.filename,
                       mime=audio.mime, on_click="ignore")
    st.caption(f"{audio.size_bytes:,} bytes · {audio.filename}")

    with st.container(border=True):
        st.subheader("Attribution")
        source = audio.video
        st.code(f"Title: {source.title}\nCreator: {source.uploader}\n"
                f"Source URL: {source.webpage_url}\nLicense: {source.license or 'Not reported by YouTube'}",
                language=None)
        if source.is_cc:
            st.caption("Creative Commons Attribution requires you to give credit when you reuse this audio.")
        if source.attribution_text:
            st.markdown("**Attribution from the video description**")
            st.code(source.attribution_text, language=None, wrap_lines=True)


def main() -> None:
    """Render the app and surface friendly errors from the downloader."""
    st.set_page_config(page_title=TITLE, page_icon="🎧")
    try:
        _startup()
        if not _access_granted():
            return

        st.title(TITLE)
        st.write("Save audio from publicly accessible YouTube videos in your preferred format.")
        url = st.text_input("YouTube URL", placeholder="https://www.youtube.com/watch?v=…",
                            on_change=_clear_video)
        if st.button("Fetch info"):
            _clear_video()
            with st.spinner("Fetching video info…"):
                st.session_state.video = fetch_info(url)

        if video := st.session_state.get("video"):
            _show_video(video)
            _show_audio_options(video)
    except DownloadError as exc:
        st.error(str(exc))
    except Exception:
        LOGGER.exception("Unexpected error in YouTube Audio Downloader")
        st.error("Something went wrong. Please try again.")

    with st.expander("How this works"):
        st.write(f"Paste a link to one video up to {MAX_DURATION_MIN} minutes long. Original audio keeps "
                 "the source format. The other options use FFmpeg to prepare the selected format.")
    st.caption("Only download audio you have permission to save. Follow the video’s license and YouTube’s terms.")


if __name__ == "__main__":
    main()

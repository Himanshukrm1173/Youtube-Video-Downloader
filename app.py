"""Streamlit interface for CC Audio Downloader."""

import hmac
import logging
import time
from dataclasses import dataclass

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from downloader import (
    MAX_DURATION_MIN,
    DownloadError,
    NotAllowedError,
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
    None: "M4A - original quality (no conversion)",
    64: "MP3 64 kbps - smallest file",
    128: "MP3 128 kbps - :green-badge[Recommended]",
    320: "MP3 320 kbps - largest file",
}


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

    st.title("CC Audio Downloader")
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
    st.session_state.pop("bitrate", None)
    st.session_state.pop("license_error", None)


def _show_video(video: VideoInfo) -> None:
    with st.container(border=True):
        if video.thumbnail:
            st.image(video.thumbnail, width=360)
        st.text(video.title)
        minutes, seconds = divmod(int(video.duration_seconds or 0), 60)
        st.text(f"{video.uploader} · {minutes:02d}:{seconds:02d}")

        if video.is_cc:
            st.markdown(":green-badge[Creative Commons - download allowed]")
        else:
            st.markdown(":red-badge[Not Creative Commons - download blocked]")
        st.text(video.license or "License not found")
        if not video.is_cc:
            st.caption("Only videos whose creator allowed reuse can be downloaded here.")


def _prepare_audio(video: VideoInfo, bitrate: int | None) -> PreparedAudio:
    now = time.monotonic()
    recent = [timestamp for timestamp in st.session_state.get("downloads", [])
              if now - timestamp < DOWNLOAD_WINDOW_SECONDS]
    if len(recent) >= DOWNLOAD_LIMIT:
        raise DownloadError(f"You can prepare up to {DOWNLOAD_LIMIT} downloads per hour. Try again later.")

    with st.spinner("Preparing audio…"):
        result = download_audio(video.webpage_url, "m4a" if bitrate is None else "mp3", bitrate)
        try:
            content = result.path.read_bytes()
        finally:
            cleanup(result.path)
    st.session_state.downloads = [*recent, time.monotonic()]
    return PreparedAudio(content, result.filename, result.mime, result.size_bytes, result.video)


def _show_audio_options(video: VideoInfo) -> None:
    bitrate = st.radio("Audio format", list(FORMATS), index=2, format_func=FORMATS.__getitem__,
                       key="bitrate", on_change=_clear_audio)
    if bitrate == 128:
        st.caption("Best balance of size and quality for most songs.")
    elif bitrate == 320:
        st.caption("Higher bitrate does not improve quality if the source audio is lower.")

    if st.button("Prepare download", type="primary"):
        _clear_audio()
        try:
            st.session_state.prepared_audio = _prepare_audio(video, bitrate)
        except NotAllowedError as exc:
            _clear_video()
            st.session_state.license_error = str(exc)
            st.rerun()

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
                f"Source URL: {source.webpage_url}\nLicense: {source.license}", language=None)
        st.caption("Creative Commons Attribution requires you to give credit when you reuse this audio.")
        if source.attribution_text:
            st.markdown("**Attribution from the video description**")
            st.code(source.attribution_text, language=None, wrap_lines=True)


def main() -> None:
    """Render the app and surface friendly errors from the downloader."""
    st.set_page_config(page_title="CC Audio Downloader", page_icon="🎧")
    try:
        _startup()
        if not _access_granted():
            return

        st.title("CC Audio Downloader")
        st.write("Download audio from Creative Commons YouTube videos only.")
        url = st.text_input("YouTube URL", placeholder="https://www.youtube.com/watch?v=…",
                            on_change=_clear_video)
        if st.button("Fetch info"):
            _clear_video()
            with st.spinner("Checking the video license…"):
                st.session_state.video = fetch_info(url)

        if error := st.session_state.get("license_error"):
            st.error(error)
        if video := st.session_state.get("video"):
            _show_video(video)
            if video.is_cc:
                _show_audio_options(video)
    except DownloadError as exc:
        st.error(str(exc))
    except Exception:
        LOGGER.exception("Unexpected error in CC Audio Downloader")
        st.error("Something went wrong. Please try again.")

    with st.expander("How this works"):
        st.write(f"Paste a link to one video up to {MAX_DURATION_MIN} minutes long. The app checks the "
                 "YouTube license again when you prepare the audio. Original audio keeps its source "
                 "format if an M4A stream is unavailable.")
    st.caption("Personal-use tool. Only Creative Commons videos are allowed. "
               "You are responsible for following the license terms.")


if __name__ == "__main__":
    main()

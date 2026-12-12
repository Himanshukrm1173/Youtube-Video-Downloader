"""Read YouTube licenses and prepare audio for verified Creative Commons videos."""

import logging
import math
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from http.cookiejar import DefaultCookiePolicy
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError as YtdlpError

MAX_DURATION_MIN = 60
TEMP_ROOT = Path(tempfile.gettempdir()) / f"cc-audio-downloader-{getattr(os, 'getuid', lambda: 'user')()}"
TEMP_PREFIX = "audio-"
TEMP_MAX_AGE_SECONDS = 3600
INVALID_URL = "Enter a valid YouTube video URL."
LICENSE_BLOCKED = "Only Creative Commons videos can be downloaded."
BOT_CHECK = (
    "YouTube blocked this request (IP/bot check). This usually happens on cloud servers. "
    "Try running the app on your own laptop or home network."
)
UNAVAILABLE = "This video is private, unavailable, or restricted. Try a public YouTube video."
FFMPEG_MISSING = "MP3 needs ffmpeg and ffprobe. Install FFmpeg and add it to PATH. See the README or choose M4A."
AUDIO_MIMES = {
    ".m4a": "audio/mp4", ".mp4": "audio/mp4", ".mp3": "audio/mpeg",
    ".webm": "audio/webm", ".opus": "audio/ogg", ".ogg": "audio/ogg",
    ".aac": "audio/aac", ".flac": "audio/flac", ".wav": "audio/wav", ".mka": "audio/x-matroska",
}
LOGGER = logging.getLogger(__name__)


class DownloadError(Exception):
    """An error that can be shown to the user."""


class InvalidUrlError(DownloadError):
    """The input is not a supported single-video URL."""


class NotAllowedError(DownloadError):
    """The video lacks an explicit Creative Commons license."""


class VideoUnavailableError(DownloadError):
    """The video is inaccessible or outside the supported duration."""


class BotCheckError(DownloadError):
    """YouTube refused the request with a bot check or HTTP denial."""


class FFmpegMissingError(DownloadError):
    """The system binaries required by MP3 conversion are missing."""


@dataclass(frozen=True)
class AudioFormat:
    """An audio-only format reported by yt-dlp."""

    format_id: str
    ext: str
    abr: float | None
    acodec: str | None


@dataclass(frozen=True)
class VideoInfo:
    """Metadata and license reported for a single video."""

    video_id: str
    title: str
    uploader: str
    duration_seconds: float | None
    thumbnail: str | None
    webpage_url: str
    license: str | None
    is_cc: bool
    available_audio_formats: list[AudioFormat]
    attribution_text: str | None = None


@dataclass(frozen=True)
class AudioDownload:
    """Prepared audio in an owned temporary directory. Call cleanup after use."""

    path: Path
    size_bytes: int
    filename: str
    mime: str
    video: VideoInfo


def validate_url(url: str) -> str:
    """Normalize a supported YouTube video URL and reject playlist URLs."""
    try:
        parsed = urlsplit(url.strip())
        host = parsed.hostname
    except ValueError as exc:
        raise InvalidUrlError(INVALID_URL) from exc
    query = parse_qs(parsed.query, keep_blank_values=True)
    if (parsed.scheme not in {"https", "http"} or parsed.netloc.lower() != host or "list" in query):
        raise InvalidUrlError(INVALID_URL)

    video_id = ""
    path = parsed.path.strip("/").split("/")
    if host in {"youtu.be", "www.youtu.be"} and len(path) == 1:
        video_id = path[0]
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}:
        if path == ["watch"] and len(query.get("v", [])) == 1:
            video_id = query["v"][0]
        elif len(path) == 2 and path[0] == "shorts":
            video_id = path[1]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise InvalidUrlError(INVALID_URL)
    return f"https://www.youtube.com/watch?v={video_id}"


def is_creative_commons(license_str: str | None) -> bool:
    """Allow only a license that explicitly contains Creative Commons."""
    return isinstance(license_str, str) and "creative commons" in license_str.casefold()


def sanitize_filename(title: str, extension: str) -> str:
    """Return an ASCII filename of at most 120 characters, including its extension."""
    stem = re.sub(r"[^A-Za-z0-9 _-]+", "_", title).strip(" _-") or "audio"
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", stem, flags=re.IGNORECASE):
        stem = f"_{stem}"
    suffix = re.sub(r"[^a-z0-9]", "", extension.casefold())[:10] or "audio"
    stem = stem[:119 - len(suffix)].rstrip(" _-") or "audio"
    return f"{stem}.{suffix}"


def _map_error(exc: YtdlpError) -> DownloadError:
    message = str(exc).casefold().replace("’", "'")
    if "not a bot" in message or re.search(r"\bhttp(?: error)?\s+(?:403|429)\b", message):
        return BotCheckError(BOT_CHECK)
    if "not found" in message and ("ffmpeg" in message or "ffprobe" in message):
        return FFmpegMissingError(FFMPEG_MISSING)
    if any(reason in message for reason in (
        "private", "unavailable", "removed", "age-restrict", "confirm your age",
        "not available in your", "not made this video available", "not available from your",
        "region-block", "geo-restrict", "not available in this country", "members-only",
    )):
        return VideoUnavailableError(UNAVAILABLE)
    if any(reason in message for reason in (
        "timed out", "timeout", "network", "connection", "http error", "certificate",
        "unable to download webpage", "unable to download api page", "name resolution",
    )):
        return DownloadError("Could not connect to YouTube. Check your network and try again.")
    return DownloadError("YouTube could not provide this video or audio. Try another public video.")


def _extract(url: str, *, download: bool, **options: Any) -> dict[str, Any]:
    settings = {
        "noplaylist": True, "quiet": True, "no_warnings": True, "noprogress": True,
        "socket_timeout": 15, "allowed_extractors": ["youtube"], "cachedir": False,
        # Format probes can transfer bytes before yt-dlp runs the final match filter.
        "check_formats": False,
        "proxy": "", "geo_bypass": False, "retries": 0, "fragment_retries": 0,
        "extractor_retries": 0, **options,
    }
    try:
        with YoutubeDL(settings) as ydl:
            # Prevent sending or accepting cookies, including anonymous preferences.
            ydl.cookiejar.set_policy(DefaultCookiePolicy(allowed_domains=()))
            info = ydl.extract_info(url, download=download)
    except YtdlpError as exc:
        raise _map_error(exc) from exc
    return _single_video(info, url)


def _single_video(info: dict[str, Any] | None, url: str) -> dict[str, Any]:
    if not info:
        raise VideoUnavailableError(UNAVAILABLE)
    if info.get("_type") in {"playlist", "multi_video"} or "entries" in info:
        raise InvalidUrlError(INVALID_URL)
    if info.get("id") != url.rsplit("=", 1)[1] or info.get("availability") in {
        "private", "premium_only", "subscriber_only", "needs_auth",
    }:
        raise VideoUnavailableError(UNAVAILABLE)
    return info


def _check_duration(duration: float | None, live_status: str | None) -> None:
    if live_status in {"is_live", "is_upcoming"} or not isinstance(duration, (int, float)):
        raise VideoUnavailableError("Choose a finished video with a known duration.")
    if not math.isfinite(duration) or duration < 0:
        raise VideoUnavailableError("The video duration could not be verified.")
    if duration > MAX_DURATION_MIN * 60:
        raise VideoUnavailableError(f"Choose a video {MAX_DURATION_MIN} minutes long or shorter.")


def _attribution_block(description: str) -> str | None:
    header = re.search(r"(?im)^[ \t=*-]*attribution text[ \t:=*-]*(?:\r?\n|$)", description)
    if not header:
        return None
    lines = []
    for line in description[header.end():].lstrip().splitlines():
        marker = line.strip(" \t=*-:").casefold()
        if not marker or marker == "end of text":
            break
        lines.append(line)
    return "\n".join(lines).strip()[:2000] or None


def _video_info(url: str, info: dict[str, Any]) -> VideoInfo:
    license_name = info.get("license")
    formats = [
        AudioFormat(item["format_id"], item["ext"], item.get("abr"), item.get("acodec"))
        for item in info.get("formats", [])
        if item.get("vcodec") == "none" and item.get("acodec") not in {None, "none"}
        and item.get("format_id") and item.get("ext")
    ]
    return VideoInfo(
        video_id=info["id"], title=info.get("title") or "Untitled video",
        uploader=info.get("uploader") or info.get("channel") or "Unknown creator",
        duration_seconds=info.get("duration"), thumbnail=info.get("thumbnail"), webpage_url=url,
        license=license_name if isinstance(license_name, str) else None,
        is_cc=is_creative_commons(license_name), available_audio_formats=formats,
        attribution_text=_attribution_block(info.get("description") or ""),
    )


def fetch_info(url: str) -> VideoInfo:
    """Fetch and check metadata without downloading any media."""
    url = validate_url(url)
    info = _extract(url, download=False)
    _check_duration(info.get("duration"), info.get("live_status"))
    return _video_info(url, info)


def _remove_folder(folder: Path) -> None:
    if (folder.parent != TEMP_ROOT or not folder.name.startswith(TEMP_PREFIX)
            or folder.is_symlink() or TEMP_ROOT.is_symlink()):
        return
    try:
        shutil.rmtree(folder)
    except FileNotFoundError:
        pass
    except OSError:
        LOGGER.warning("Could not remove a temporary audio directory", exc_info=True)


def cleanup(path: str | Path) -> None:
    """Delete the application's temporary directory that contains the given audio file."""
    _remove_folder(Path(path).parent)


def sweep_stale_downloads() -> None:
    """Delete owned download directories last modified more than one hour ago."""
    if TEMP_ROOT.is_symlink() or not TEMP_ROOT.is_dir():
        return
    cutoff = time.time() - TEMP_MAX_AGE_SECONDS
    try:
        for folder in TEMP_ROOT.iterdir():
            if not folder.is_symlink() and folder.is_dir() and folder.stat().st_mtime < cutoff:
                _remove_folder(folder)
    except OSError:
        LOGGER.warning("Could not finish checking temporary audio directories", exc_info=True)


def download_audio(url: str, mode: str, bitrate: int | str | None = None) -> AudioDownload:
    """Verify the current license, then prepare one audio file in a fresh directory."""
    url = validate_url(url)
    if mode not in {"m4a", "mp3"}:
        raise DownloadError("Choose original audio or MP3.")
    quality = "128" if bitrate is None else str(bitrate)
    if mode == "mp3" and quality not in {"64", "128", "320"}:
        raise DownloadError("Choose MP3 at 64, 128, or 320 kbps.")

    video = fetch_info(url)
    if not video.is_cc:
        raise NotAllowedError(LICENSE_BLOCKED)
    if mode == "mp3" and not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
        raise FFmpegMissingError(FFMPEG_MISSING)

    def check_license(info: dict[str, Any], *, incomplete: bool) -> None:
        # Also check the final extraction, before yt-dlp opens a media stream.
        if not incomplete:
            info = _single_video(info, url)
            if not is_creative_commons(info.get("license")):
                raise NotAllowedError(LICENSE_BLOCKED)
            _check_duration(info.get("duration"), info.get("live_status"))

    TEMP_ROOT.mkdir(mode=0o700, exist_ok=True)
    if TEMP_ROOT.is_symlink():
        raise DownloadError("The temporary audio directory could not be opened safely.")
    folder = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX, dir=TEMP_ROOT))
    try:
        options = {"outtmpl": str(folder / "audio.%(ext)s"), "match_filter": check_license}
        if mode == "m4a":
            options.update(format="bestaudio[ext=m4a]/bestaudio", fixup="never", hls_prefer_native=True)
        else:
            options.update(format="bestaudio", postprocessors=[{
                "key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": quality,
            }])
        info = _extract(url, download=True, **options)
        outputs = [file for file in folder.iterdir() if file.stem == "audio" and file.is_file()
                   and file.suffix in AUDIO_MIMES and (mode != "mp3" or file.suffix == ".mp3")]
        if len(outputs) != 1 or (size := outputs[0].stat().st_size) == 0:
            raise DownloadError("A complete audio file could not be created. Try another format.")
        source = outputs[0]
        video = _video_info(url, info)
        filename = sanitize_filename(video.title, source.suffix)
        path = source.rename(folder / filename)
        return AudioDownload(path, size, filename, AUDIO_MIMES[path.suffix], video)
    except BaseException:
        _remove_folder(folder)
        raise

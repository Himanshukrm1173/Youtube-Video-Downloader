import os
import re
import secrets
import shutil
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
from streamlit.testing.v1 import AppTest
from yt_dlp.extractor.youtube import YoutubeIE

import downloader
from downloader import (
    MAX_DURATION_MIN,
    BotCheckError,
    DownloadError,
    FFmpegMissingError,
    InvalidUrlError,
    VideoUnavailableError,
    cleanup,
    download_audio,
    fetch_info,
    is_creative_commons,
    sanitize_filename,
    sweep_stale_downloads,
    validate_url,
)

BLOCK_URL = "https://www.youtube.com/watch?v=fRh_vgS2dFE"
CC_URL = "https://www.youtube.com/watch?v=IMLQFahPpuo"
VIDEO_ID = "IMLQFahPpuo"
CC_LICENSE = "Creative Commons Attribution license (reuse allowed)"
APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


def metadata(**changes):
    return {
        "id": VIDEO_ID, "title": "Test track", "uploader": "Test creator", "duration": 65,
        "thumbnail": "https://i.ytimg.com/vi/IMLQFahPpuo/default.jpg", "license": CC_LICENSE,
        "description": "== Attribution text ==\nTest track by Test creator\n== End of text ==\nMore text",
        "formats": [
            {"format_id": "140", "ext": "m4a", "abr": 128, "vcodec": "none", "acodec": "mp4a.40.2",
             "url": "https://example.invalid/test.m4a"},
            {"format_id": "18", "ext": "mp4", "vcodec": "avc1", "acodec": "mp4a.40.2"},
        ], **changes,
    }


@pytest.fixture
def temp_root(monkeypatch, tmp_path):
    root = tmp_path / "download-data"
    monkeypatch.setattr(downloader, "TEMP_ROOT", root)
    return root


@pytest.fixture
def ydl(monkeypatch):
    client = MagicMock()
    client.__enter__.return_value = client
    factory = Mock(return_value=client)
    monkeypatch.setattr(downloader, "YoutubeDL", factory)
    return client, factory


@pytest.mark.parametrize("url", [
    f"https://youtube.com/watch?v={VIDEO_ID}&t=10s&si=tracking#fragment",
    f"https://youtu.be/{VIDEO_ID}?si=tracking",
    f"https://www.youtube.com/shorts/{VIDEO_ID}?feature=share",
    f"https://music.youtube.com/watch?v={VIDEO_ID}&feature=share",
])
def test_validate_video_url(url):
    assert validate_url(url) == CC_URL


@pytest.mark.parametrize("url", [
    "https://youtube.com/playlist?list=PLtest", f"{CC_URL}&list=PLtest",
    "https://youtube.com/@example", "random text", f"https://example.com/watch?v={VIDEO_ID}",
    f"https://youtube.com.example.com/watch?v={VIDEO_ID}", f"https://other@youtube.com/watch?v={VIDEO_ID}",
])
def test_reject_invalid_url(url):
    with pytest.raises(InvalidUrlError, match=r"Enter a valid YouTube video URL\."):
        validate_url(url)


@pytest.mark.parametrize(("license_name", "allowed"), [
    (CC_LICENSE, True), ("CREATIVE COMMONS", True),
    ("Standard YouTube License", False), (None, False), ("", False), ("unknown", False),
])
def test_creative_commons_label(license_name, allowed):
    assert is_creative_commons(license_name) is allowed


def test_fetch_info_reads_metadata_only(ydl):
    client, factory = ydl
    client.extract_info.return_value = metadata()
    video = fetch_info(CC_URL)
    client.extract_info.assert_called_once_with(CC_URL, download=False)
    options = factory.call_args.args[0]
    assert options["noplaylist"] and options["quiet"] and options["no_warnings"]
    assert options["check_formats"] is False
    assert options["socket_timeout"] == 15 and options["proxy"] == "" and not options["geo_bypass"]
    assert client.cookiejar.set_policy.call_args.args[0].allowed_domains() == ()
    assert video.is_cc and video.license == CC_LICENSE
    assert video.video_id == VIDEO_ID and video.webpage_url == CC_URL
    assert video.duration_seconds == 65 and video.thumbnail
    assert video.attribution_text == "Test track by Test creator"
    assert video.available_audio_formats == [downloader.AudioFormat("140", "m4a", 128, "mp4a.40.2")]


@pytest.mark.parametrize("license_name", ["Standard YouTube License", None, "", "unknown"])
def test_accessible_video_can_download_with_any_license(ydl, temp_root, license_name):
    client, factory = ydl

    def extract(_, *, download):
        info = metadata(license=license_name, availability="public")
        if download:
            settings = factory.call_args.args[0]
            settings["match_filter"](info, incomplete=False)
            Path(settings["outtmpl"].replace("%(ext)s", "m4a")).write_bytes(b"test audio")
        return info

    client.extract_info.side_effect = extract
    result = download_audio(CC_URL, "m4a")
    try:
        assert result.path.is_file() and result.video.license == license_name
        assert [call.kwargs["download"] for call in client.extract_info.call_args_list] == [False, True]
    finally:
        cleanup(result.path)
    assert not list(temp_root.iterdir())


@pytest.mark.parametrize("changes", [{"availability": "private"}, {"duration": MAX_DURATION_MIN * 60 + 1}])
def test_rechecks_final_extraction_before_media_transfer(monkeypatch, temp_root, changes):
    updated = metadata(**changes)
    updated["formats"][0]["__needs_testing"] = True
    extractor = Mock(side_effect=[metadata(), updated])
    transfer = Mock()
    monkeypatch.setattr(YoutubeIE, "_real_extract", extractor)
    monkeypatch.setattr(downloader.YoutubeDL, "dl", transfer)
    with pytest.raises(VideoUnavailableError):
        download_audio(CC_URL, "m4a")
    assert extractor.call_count == 2
    transfer.assert_not_called()
    assert not list(temp_root.iterdir())


@pytest.mark.parametrize(("message", "error"), [
    ("Sign in to confirm you're not a bot", BotCheckError),
    ("Sign in to confirm you’re not a bot", BotCheckError),
    ("unable to download video data: HTTP Error 403: Forbidden", BotCheckError),
    ("This is a private video", VideoUnavailableError),
    ("This video has been removed", VideoUnavailableError),
    ("This video is unavailable", VideoUnavailableError),
    ("Sign in to confirm your age", VideoUnavailableError),
    ("This video is not available in your country", VideoUnavailableError),
    ("Network connection timed out", DownloadError),
    ("ffprobe and ffmpeg not found", FFmpegMissingError),
])
def test_yt_dlp_error_mapping(ydl, message, error):
    client, _ = ydl
    client.extract_info.side_effect = downloader.YtdlpError(message)
    with pytest.raises(error) as caught:
        fetch_info(CC_URL)
    assert type(caught.value) is error
    if error is BotCheckError:
        assert str(caught.value) == downloader.BOT_CHECK


def test_duration_limit(ydl):
    client, _ = ydl
    client.extract_info.return_value = metadata(duration=MAX_DURATION_MIN * 60 + 0.5)
    with pytest.raises(VideoUnavailableError, match=f"{MAX_DURATION_MIN} minutes"):
        download_audio(CC_URL, "m4a")
    client.extract_info.assert_called_once_with(CC_URL, download=False)
    client.extract_info.return_value = metadata(duration=MAX_DURATION_MIN * 60)
    assert fetch_info(CC_URL).duration_seconds == MAX_DURATION_MIN * 60


def test_filename_sanitizer():
    result = sanitize_filename('../<track>?"bad\\name|' + "a" * 150, ".mp3")
    assert re.fullmatch(r"[a-zA-Z0-9 _-]+\.mp3", result) and len(result) == 120
    assert sanitize_filename("CON", ".m4a") == "_CON.m4a"
    assert sanitize_filename("日本語", ".m4a") == "audio.m4a"


def test_mp3_requires_ffmpeg(ydl, monkeypatch):
    client, _ = ydl
    client.extract_info.return_value = metadata()
    monkeypatch.setattr(shutil, "which", lambda _: None)
    with pytest.raises(FFmpegMissingError, match="Install FFmpeg"):
        download_audio(CC_URL, "mp3", 128)
    client.extract_info.assert_called_once_with(CC_URL, download=False)


@pytest.mark.parametrize(("mode", "bitrate", "extension", "mime"), [
    ("m4a", None, "m4a", "audio/mp4"),
    ("m4a", None, "webm", "audio/webm"),
    ("mp3", 64, "mp3", "audio/mpeg"),
    ("mp3", 128, "mp3", "audio/mpeg"),
    ("mp3", 224, "mp3", "audio/mpeg"),
    ("mp3", 320, "mp3", "audio/mpeg"),
    ("aac", None, "m4a", "audio/mp4"),
    ("opus", None, "opus", "audio/ogg"),
    ("flac", None, "flac", "audio/flac"),
    ("wav", None, "wav", "audio/wav"),
])
def test_download_options_and_cleanup(ydl, temp_root, monkeypatch, mode, bitrate, extension, mime):
    client, factory = ydl
    monkeypatch.setattr(shutil, "which", lambda tool: tool if mode != "m4a" else None)

    def extract(_, *, download):
        info = metadata()
        if download:
            settings = factory.call_args.args[0]
            settings["match_filter"](info, incomplete=False)
            Path(settings["outtmpl"].replace("%(ext)s", extension)).write_bytes(b"test audio")
        return info

    client.extract_info.side_effect = extract
    result = download_audio(CC_URL, mode, bitrate)
    try:
        settings = factory.call_args.args[0]
        if mode == "m4a":
            assert settings["format"] == "bestaudio[ext=m4a]/bestaudio"
            assert "postprocessors" not in settings
        else:
            assert settings["format"] == "bestaudio"
            expected = {"key": "FFmpegExtractAudio", "preferredcodec": "m4a" if mode == "aac" else mode}
            if mode == "mp3":
                expected["preferredquality"] = str(bitrate)
            assert settings["postprocessors"] == [expected]
        assert result.filename == f"Test track.{extension}" and result.mime == mime
        assert result.path.is_file() and result.size_bytes == len(b"test audio")
    finally:
        cleanup(result.path)
    assert not list(temp_root.iterdir())


def test_startup_sweep_only_deletes_owned_stale_directories(temp_root):
    for name in ("audio-old", "audio-fresh", "unrelated"):
        (temp_root / name).mkdir(parents=True)
    then = time.time() - 3601
    for name in ("audio-old", "unrelated"):
        os.utime(temp_root / name, times=(then, then))
    sweep_stale_downloads()
    assert {entry.name for entry in temp_root.iterdir()} == {"audio-fresh", "unrelated"}


def test_ui_shows_options_when_license_is_missing(ydl):
    client, _ = ydl
    client.extract_info.return_value = metadata(license=None)
    app = AppTest.from_file(str(APP_PATH))
    app.secrets["APP_PASSWORD"] = None
    app.run()
    app.text_input[0].set_value(CC_URL)
    app.button[0].click().run()
    assert not app.exception
    assert any("Not reported by YouTube" in item.value for item in app.text)
    assert app.selectbox[0].options == ["Original audio (no conversion)", "MP3", "M4A (AAC)", "Opus", "FLAC", "WAV"]
    assert not app.get("download_button")


def test_ui_prepares_audio_and_limits_downloads(monkeypatch, tmp_path):
    video = downloader._video_info(CC_URL, metadata())
    monkeypatch.setattr(downloader, "fetch_info", lambda _: video)
    path = tmp_path / "audio.mp3"
    path.write_bytes(b"fake audio")
    prepare = Mock(return_value=downloader.AudioDownload(path, 10, path.name, "audio/mpeg", video))
    monkeypatch.setattr(downloader, "download_audio", prepare)
    monkeypatch.setattr(downloader, "cleanup", Path.unlink)

    app = AppTest.from_file(str(APP_PATH))
    app.secrets["APP_PASSWORD"] = None
    app.run()
    app.text_input[0].set_value(CC_URL)
    app.button[0].click().run()
    assert app.selectbox[0].value == "mp3"
    assert app.selectbox[1].value == 128
    assert len(app.selectbox[1].options) == 8
    app.button[1].click().run()
    assert not app.exception and app.get("download_button")
    assert not path.exists() and CC_URL in app.code[0].value
    prepare.assert_called_once_with(CC_URL, "mp3", 128)
    app.session_state["downloads"] = [time.monotonic()] * 10
    app.button[1].click().run()
    assert not app.exception and "10 downloads per hour" in app.error[0].value
    prepare.assert_called_once()


def test_ui_password_gate():
    app = AppTest.from_file(str(APP_PATH))
    password = secrets.token_hex(8)
    app.secrets["APP_PASSWORD"] = password
    app.run()
    assert app.text_input[0].label == "Password"
    app.text_input[0].set_value("incorrect")
    app.button[0].click().run()
    assert app.error[0].value == "That password is incorrect."
    app.text_input[0].set_value(password)
    app.button[0].click().run()
    assert not app.exception and app.text_input[0].label == "YouTube URL"


@contextmanager
def live_request():
    try:
        yield
    except BotCheckError:
        pytest.xfail("BLOCKED BY YOUTUBE (IP/bot check)")


@pytest.mark.live
@pytest.mark.skipif(os.environ.get("RUN_LIVE") != "1", reason="Set RUN_LIVE=1 to contact YouTube")
class TestLive:
    def test_read_standard_video_info(self, record_property):
        with live_request():
            video = fetch_info(BLOCK_URL)
            assert not video.is_cc
            record_property("reported_license", video.license or "missing")

    def test_allow_cc_video(self, record_property):
        with live_request():
            video = fetch_info(CC_URL)
        assert video.is_cc and is_creative_commons(video.license)
        record_property("reported_license", video.license)

    def test_original_m4a(self, record_property):
        with live_request():
            result = download_audio(CC_URL, "m4a")
        try:
            assert result.path.is_file() and result.path.suffix == ".m4a"
            assert result.path.stat().st_size == result.size_bytes > 0
            record_property("bytes", result.size_bytes)
        finally:
            cleanup(result.path)

    @pytest.mark.parametrize("bitrate", [128, 64, 224])
    def test_mp3_bitrate(self, bitrate, record_property):
        if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
            pytest.skip("Install FFmpeg and ffprobe using the instructions in README.md")
        with live_request():
            result = download_audio(CC_URL, "mp3", bitrate)
        try:
            assert result.path.is_file() and result.path.suffix == ".mp3"
            assert result.path.stat().st_size == result.size_bytes > 0
            output = subprocess.check_output([
                "ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=bit_rate",
                "-of", "default=noprint_wrappers=1:nokey=1", str(result.path),
            ], text=True, timeout=15)
            measured = int(output.strip()) / 1000
            assert bitrate - 8 <= measured <= bitrate + 8
            record_property("kbps", measured)
            record_property("bytes", result.size_bytes)
        finally:
            cleanup(result.path)

    def test_invalid_url(self):
        with pytest.raises(InvalidUrlError, match="Enter a valid YouTube video URL"):
            fetch_info("https://example.org/non-youtube-video")

    @pytest.mark.parametrize(("mode", "extension", "codec"), [
        ("aac", ".m4a", "aac"), ("opus", ".opus", "opus"),
        ("flac", ".flac", "flac"), ("wav", ".wav", "pcm_s16le"),
    ])
    def test_converted_audio_codec(self, mode, extension, codec):
        if not all(shutil.which(tool) for tool in ("ffmpeg", "ffprobe")):
            pytest.skip("Install FFmpeg and ffprobe using the instructions in README.md")
        with live_request():
            result = download_audio(CC_URL, mode)
        try:
            assert result.path.suffix == extension
            assert result.path.stat().st_size == result.size_bytes > 0
            output = subprocess.check_output([
                "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,codec_type",
                "-of", "csv=p=0", str(result.path),
            ], text=True, timeout=15)
            assert output.strip() == f"{codec},audio"
        finally:
            cleanup(result.path)

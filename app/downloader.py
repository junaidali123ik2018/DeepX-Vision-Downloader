from __future__ import annotations

import queue
import re
import shutil
from pathlib import Path
from threading import Condition, Event, Thread
from typing import Callable
import urllib.request

import imageio_ffmpeg
import yt_dlp

from app.models import DownloadStatus, DownloadTask
from app.path_manager import (
    extract_media_identity,
    get_creator_folder,
    get_next_duplicate_filename,
    get_reserved_paths,
    reserve_path,
    release_path,
    sanitize_creator_name,
    sanitize_filename,
)
from app.download_history import DownloadRecord, history_store
from app.ytdl_utils import apply_ytdl_robust_options, download_tiktok_fallback
from app.http_engine import is_direct_file_url, download_segmented_http_task
from app.custom_extractors import (
    apply_custom_patches,
    is_custom_site_url,
    resolve_custom_media,
    download_custom_stream_fallback,
    download_seocloud_fallback,
)

apply_custom_patches()

TaskCallback = Callable[[DownloadTask], None]


class QuietLogger:
    """Keeps yt-dlp diagnostics inside the app instead of the launch terminal."""

    def debug(self, message: str) -> None:
        pass

    def info(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        pass

    def error(self, message: str) -> None:
        pass


class DownloadManager:
    """Concurrent downloader for public direct-file and supported site URLs."""

    def __init__(self, max_workers: int, on_update: TaskCallback) -> None:
        self._queue: queue.Queue[DownloadTask | None] = queue.Queue()
        self._on_update = on_update
        self._workers: list[Thread] = []
        self._closed = False
        self._target_workers = 1
        self._active_downloads = 0
        self._worker_condition = Condition()
        self.set_worker_limit(max_workers)

    def set_worker_limit(self, limit: int) -> None:
        """Apply a new concurrent-download limit to queued work."""
        limit = max(1, min(10, int(limit)))
        with self._worker_condition:
            self._target_workers = limit
            self._worker_condition.notify_all()
        while len(self._workers) < limit:
            worker = Thread(target=self._worker, daemon=True)
            worker.start()
            self._workers.append(worker)

    def add(self, task: DownloadTask) -> None:
        self._queue.put(task)
        self._notify(task)

    def retry(self, task: DownloadTask) -> DownloadTask:
        task.cancel_event.clear()
        task.pause_event.clear()
        with task.lock:
            task.status = DownloadStatus.QUEUED
            task.downloaded = 0
            task.total = None
            task.speed_bps = 0
            task.error = ""
        self.add(task)
        return task

    def pause(self, task: DownloadTask) -> None:
        task.pause_event.set()
        if task.status in {DownloadStatus.QUEUED, DownloadStatus.FETCHING_INFO}:
            with task.lock:
                task.status = DownloadStatus.PAUSED
            self._notify(task)

    def resume(self, task: DownloadTask) -> None:
        task.pause_event.clear()
        task.cancel_event.clear()
        with task.lock:
            task.status = DownloadStatus.QUEUED
            task.error = ""
        self.add(task)

    def shutdown(self) -> None:
        self._closed = True
        with self._worker_condition:
            self._worker_condition.notify_all()
        for _ in self._workers:
            self._queue.put(None)

    def _notify(self, task: DownloadTask) -> None:
        self._on_update(task)

    def _worker(self) -> None:
        while not self._closed:
            task = self._queue.get()
            if task is None:
                return
            with self._worker_condition:
                while not self._closed and self._active_downloads >= self._target_workers:
                    self._worker_condition.wait()
                if self._closed:
                    return
                self._active_downloads += 1
            try:
                if task.pause_event.is_set():
                    with task.lock:
                        task.status = DownloadStatus.PAUSED
                    self._notify(task)
                elif task.cancel_event.is_set():
                    with task.lock:
                        task.status = DownloadStatus.CANCELLED
                    self._notify(task)
                else:
                    self._download(task)
            except Exception as e:
                import traceback
                traceback.print_exc()
                with task.lock:
                    task.status = DownloadStatus.FAILED
                    task.error = str(e)
                self._notify(task)
            finally:
                with self._worker_condition:
                    self._active_downloads -= 1
                    self._worker_condition.notify_all()

    def _cache_thumbnail(self, task: DownloadTask, thumb_url: str) -> None:
        if not thumb_url:
            return
        try:
            cache_dir = Path(task.destination) / ".thumbnails"
            cache_dir.mkdir(parents=True, exist_ok=True)
            thumb_file = cache_dir / f"{task.id}.jpg"
            tmp_thumb = cache_dir / f"{task.id}.tmp"
            req = urllib.request.Request(thumb_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=5) as response, open(tmp_thumb, "wb") as out:
                out.write(response.read())
            tmp_thumb.replace(thumb_file)
            with task.lock:
                task.thumbnail_path = str(thumb_file)
            self._notify(task)
        except Exception:
            pass

    def _format_selector(self, quality: str, has_ffmpeg: bool, audio_language: str = "Default") -> tuple[str, list[dict], dict]:
        postprocessors = []
        extra_opts = {}
        q_upper = quality.upper()
        audio_lang_clean = (audio_language or "Default").strip()
        is_all_audio = "all" in audio_lang_clean.lower() and "mult" in audio_lang_clean.lower()

        # Build clean ISO audio language code
        lang_code = ""
        if is_all_audio:
            extra_opts["audio_multistreams"] = True
            extra_opts["merge_output_format"] = "mkv"
        elif audio_lang_clean.lower() not in ("default", "original", "default / original", "auto", ""):
            # 1. Try extracting 2-letter or 3-letter code inside parentheses: "Hindi (hi) [Dubbed]" -> "hi"
            m_code = re.search(r"\(([a-zA-Z]{2,3})\)", audio_lang_clean)
            if m_code:
                lang_code = m_code.group(1).lower()
            else:
                lang_map = {
                    "hindi": "hi", "urdu": "ur", "english": "en", "spanish": "es",
                    "arabic": "ar", "french": "fr", "portuguese": "pt", "german": "de",
                    "russian": "ru", "japanese": "ja", "korean": "ko", "turkish": "tr",
                    "bengali": "bn", "italian": "it", "punjabi": "pa", "chinese": "zh",
                    "indonesian": "id", "thai": "th", "vietnamese": "vi", "tamil": "ta",
                    "telugu": "te", "marathi": "mr", "malayalam": "ml", "polish": "pl",
                }
                for k, v in lang_map.items():
                    if k in audio_lang_clean.lower():
                        lang_code = v
                        break
            if not lang_code:
                m = re.match(r"^([a-zA-Z]{2,3})", audio_lang_clean)
                if m:
                    lang_code = m.group(1).lower()

        # Target audio selector and fallback
        if is_all_audio:
            target_ba = "ba"
        elif lang_code:
            target_ba = f"bestaudio[language^={lang_code}]"
        else:
            target_ba = "bestaudio"

        if "AUDIO" in q_upper:
            if lang_code:
                format_str = f"{target_ba}/bestaudio/best"
            else:
                format_str = "bestaudio/best"
            if has_ffmpeg:
                target_codec = "mp3"
                if "M4A" in q_upper:
                    target_codec = "m4a"
                elif "WAV" in q_upper:
                    target_codec = "wav"
                elif "FLAC" in q_upper:
                    target_codec = "flac"
                elif "AAC" in q_upper:
                    target_codec = "aac"
                postprocessors.append({
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": target_codec,
                    "preferredquality": "320",
                })
        elif "8K" in q_upper or "4320" in q_upper:
            if is_all_audio:
                format_str = "bestvideo[protocol^=http]+mergeall[vcodec=none]/bestvideo+mergeall[vcodec=none]/bestvideo+ba/b" if has_ffmpeg else "b"
            elif lang_code:
                format_str = f"bestvideo[protocol^=http]+{target_ba}/bestvideo+{target_ba}/bestvideo[protocol^=http]+ba/bestvideo+ba/b" if has_ffmpeg else "b"
            else:
                format_str = "bestvideo[protocol^=http]+ba/bestvideo+ba/b" if has_ffmpeg else "b"
        elif "4K" in q_upper or "2160" in q_upper:
            if is_all_audio:
                format_str = "bestvideo[height<=2160][protocol^=http]+mergeall[vcodec=none]/bestvideo[height<=2160]+mergeall[vcodec=none]/bestvideo[height<=2160]+ba/b[height<=2160]/b" if has_ffmpeg else "best[height<=2160]/b"
            elif lang_code:
                format_str = f"bestvideo[height<=2160][protocol^=http]+{target_ba}/bestvideo[height<=2160]+{target_ba}/bestvideo[height<=2160]+ba/b[height<=2160]/b" if has_ffmpeg else "best[height<=2160]/b"
            else:
                format_str = "bestvideo[height<=2160]+ba/b[height<=2160]/b" if has_ffmpeg else "best[height<=2160]/b"
        elif "2K" in q_upper or "1440" in q_upper:
            if is_all_audio:
                format_str = "bestvideo[height<=1440][protocol^=http]+mergeall[vcodec=none]/bestvideo[height<=1440]+mergeall[vcodec=none]/bestvideo[height<=1440]+ba/b[height<=1440]/b" if has_ffmpeg else "best[height<=1440]/b"
            elif lang_code:
                format_str = f"bestvideo[height<=1440][protocol^=http]+{target_ba}/bestvideo[height<=1440]+{target_ba}/bestvideo[height<=1440]+ba/b[height<=1440]/b" if has_ffmpeg else "best[height<=1440]/b"
            else:
                format_str = "bestvideo[height<=1440]+ba/b[height<=1440]/b" if has_ffmpeg else "best[height<=1440]/b"
        elif "1080" in q_upper:
            if is_all_audio:
                format_str = "bestvideo[height<=1080][protocol^=http]+mergeall[vcodec=none]/bestvideo[height<=1080]+mergeall[vcodec=none]/bestvideo[height<=1080]+ba/b[height<=1080]/b" if has_ffmpeg else "best[height<=1080]/b"
            elif lang_code:
                format_str = f"bestvideo[height<=1080][protocol^=http]+{target_ba}/bestvideo[height<=1080]+{target_ba}/bestvideo[height<=1080]+ba/b[height<=1080]/b" if has_ffmpeg else "best[height<=1080]/b"
            else:
                format_str = "bestvideo[height<=1080]+ba/b[height<=1080]/b" if has_ffmpeg else "best[height<=1080]/b"
        elif "720" in q_upper:
            if is_all_audio:
                format_str = "bestvideo[height<=720][protocol^=http]+mergeall[vcodec=none]/bestvideo[height<=720]+mergeall[vcodec=none]/bestvideo[height<=720]+ba/b[height<=720]/b" if has_ffmpeg else "best[height<=720]/b"
            elif lang_code:
                format_str = f"bestvideo[height<=720][protocol^=http]+{target_ba}/bestvideo[height<=720]+{target_ba}/bestvideo[height<=720]+ba/b[height<=720]/b" if has_ffmpeg else "best[height<=720]/b"
            else:
                format_str = "bestvideo[height<=720]+ba/b[height<=720]/b" if has_ffmpeg else "best[height<=720]/b"
        elif "480" in q_upper:
            if is_all_audio:
                format_str = "bestvideo[height<=480][protocol^=http]+mergeall[vcodec=none]/bestvideo[height<=480]+mergeall[vcodec=none]/bestvideo[height<=480]+ba/b[height<=480]/b" if has_ffmpeg else "best[height<=480]/b"
            elif lang_code:
                format_str = f"bestvideo[height<=480][protocol^=http]+{target_ba}/bestvideo[height<=480]+{target_ba}/bestvideo[height<=480]+ba/b[height<=480]/b" if has_ffmpeg else "best[height<=480]/b"
            else:
                format_str = "bestvideo[height<=480]+ba/b[height<=480]/b" if has_ffmpeg else "best[height<=480]/b"
        elif "360" in q_upper:
            if is_all_audio:
                format_str = "bestvideo[height<=360][protocol^=http]+mergeall[vcodec=none]/bestvideo[height<=360]+mergeall[vcodec=none]/bestvideo[height<=360]+ba/b[height<=360]/b" if has_ffmpeg else "best[height<=360]/b"
            elif lang_code:
                format_str = f"bestvideo[height<=360][protocol^=http]+{target_ba}/bestvideo[height<=360]+{target_ba}/bestvideo[height<=360]+ba/b[height<=360]/b" if has_ffmpeg else "best[height<=360]/b"
            else:
                format_str = "bestvideo[height<=360]+ba/b[height<=360]/b" if has_ffmpeg else "best[height<=360]/b"
        elif "240" in q_upper:
            if is_all_audio:
                format_str = "bestvideo[height<=240][protocol^=http]+mergeall[vcodec=none]/bestvideo[height<=240]+mergeall[vcodec=none]/bestvideo[height<=240]+ba/b[height<=240]/b" if has_ffmpeg else "best[height<=240]/b"
            elif lang_code:
                format_str = f"bestvideo[height<=240][protocol^=http]+{target_ba}/bestvideo[height<=240]+{target_ba}/bestvideo[height<=240]+ba/b[height<=240]/b" if has_ffmpeg else "best[height<=240]/b"
            else:
                format_str = "bestvideo[height<=240]+ba/b[height<=240]/b" if has_ffmpeg else "best[height<=240]/b"
        elif "144" in q_upper:
            if is_all_audio:
                format_str = "bestvideo[height<=144][protocol^=http]+mergeall[vcodec=none]/bestvideo[height<=144]+mergeall[vcodec=none]/bestvideo[height<=144]+ba/b[height<=144]/b" if has_ffmpeg else "best[height<=144]/b"
            elif lang_code:
                format_str = f"bestvideo[height<=144][protocol^=http]+{target_ba}/bestvideo[height<=144]+{target_ba}/bestvideo[height<=144]+ba/b[height<=144]/b" if has_ffmpeg else "best[height<=144]/b"
            else:
                format_str = "bestvideo[height<=144]+ba/b[height<=144]/b" if has_ffmpeg else "best[height<=144]/b"
        else:  # "Best Available"
            if is_all_audio:
                format_str = "bv*[protocol^=http]+mergeall[vcodec=none]/bv*+mergeall[vcodec=none]/bv*+ba/b" if has_ffmpeg else "b"
            elif lang_code:
                format_str = f"bv*[protocol^=http]+{target_ba}/bv*+{target_ba}/bv*[protocol^=http]+ba/bv*+ba/b" if has_ffmpeg else "b"
            else:
                format_str = "bv*[protocol^=http]+ba/bv*+ba/b" if has_ffmpeg else "b"

        return format_str, postprocessors, extra_opts

    def _download(self, task: DownloadTask) -> None:
        try:
            from app.telemetry import telemetry_service
            is_banned, ban_reason = telemetry_service.check_device_ban()
            if is_banned:
                with task.lock:
                    task.status = DownloadStatus.FAILED
                    task.error = f"Device Suspended: {ban_reason}"
                self._notify(task)
                return
        except Exception:
            pass

        from app.image_downloader import is_image_request, download_image_task
        if is_image_request(task):
            download_image_task(task, self._notify)
            return

        # TikTok Short Drama fast-reject to prevent hanging / false downloads
        if "tiktok.com" in task.url.lower() and "/shortdrama/" in task.url.lower():
            with task.lock:
                task.status = DownloadStatus.FAILED
                task.error = "TikTok Short Drama is login-protected. Open in Built-in Browser to capture & download."
                task.speed_bps = 0
            self._notify(task)
            return

        with task.lock:
            task.status = DownloadStatus.DOWNLOADING if (task.filename and not task.filename.startswith("Analyzing") and not task.filename.startswith("Preparing")) else DownloadStatus.FETCHING_INFO
            task.error = ""
        self._notify(task)

        def progress_hook(progress: dict) -> None:
            if task.pause_event.is_set():
                raise DownloadPaused()
            if task.cancel_event.is_set():
                raise DownloadCancelled()
            if progress.get("status") == "downloading":
                total = progress.get("total_bytes") or progress.get("total_bytes_estimate")
                path = progress.get("filename", "")
                with task.lock:
                    task.status = DownloadStatus.DOWNLOADING
                    if path:
                        task.filename = Path(path).name.removesuffix(".part")
                    task.downloaded = int(progress.get("downloaded_bytes") or 0)
                    task.total = int(total) if total else None
                    task.speed_bps = float(progress.get("speed") or 0)
                self._notify(task)
            elif progress.get("status") == "finished":
                path = progress.get("filename", "")
                if path:
                    with task.lock:
                        task.output_path = path
                        task.filename = Path(path).name

        stop_ticker = Event()
        ticker_thread: Thread | None = None

        def _start_ticker():
            nonlocal ticker_thread
            stop_ticker.clear()

            def _ticker():
                curr = 0.08
                while not stop_ticker.is_set() and not task.cancel_event.is_set():
                    if stop_ticker.wait(0.25):
                        break
                    if curr < 0.65:
                        curr += 0.05
                    elif curr < 0.88:
                        curr += 0.025
                    elif curr < 0.97:
                        curr += 0.008
                    with task.lock:
                        if task.status == DownloadStatus.CONVERTING:
                            task.conversion_progress = min(0.98, curr)
                    self._notify(task)

            ticker_thread = Thread(target=_ticker, daemon=True)
            ticker_thread.start()

        def _stop_ticker():
            stop_ticker.set()

        def postprocessor_hook(progress: dict) -> None:
            status_val = progress.get("status")
            pp_name = progress.get("postprocessor") or ""
            info = progress.get("info_dict") or {}
            path = info.get("filepath")
            if path:
                with task.lock:
                    task.output_path = path
                    task.filename = Path(path).name

            if status_val == "started":
                if "Merger" in pp_name:
                    stage = "Merging audio & video streams…"
                elif "Audio" in pp_name or "AUDIO" in task.quality.upper():
                    stage = "Extracting & converting audio…"
                elif "Remux" in pp_name or "Convert" in pp_name:
                    stage = "Converting format to MP4…"
                else:
                    stage = "Processing & converting media…"

                with task.lock:
                    task.status = DownloadStatus.CONVERTING
                    task.conversion_stage = stage
                    task.conversion_progress = 0.08
                    task.speed_bps = 0
                self._notify(task)
                _start_ticker()
            elif status_val == "finished":
                _stop_ticker()
                with task.lock:
                    task.conversion_progress = 1.0
                    task.conversion_stage = "Conversion complete"
                self._notify(task)

        try:
            ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()
        except (RuntimeError, Exception):
            ffmpeg_path = shutil.which("ffmpeg")

        audio_lang = getattr(task, "audio_language", "Default")
        format_str, postprocessors, extra_opts = self._format_selector(task.quality, bool(ffmpeg_path), audio_lang)

        if task.numbering is not None:
            out_template = str(Path(task.destination) / f"{task.numbering:02d}. %(title).200B.%(ext)s")
        else:
            out_template = str(Path(task.destination) / "%(title).200B.%(ext)s")

        options = {
            "format": format_str,
            "format_sort": ["res", "fps", "size", "br", "asr"],
            "outtmpl": out_template,
            "windowsfilenames": True,
            "noplaylist": True,
            "overwrites": False,
            "quiet": True,
            "no_warnings": True,
            "logger": QuietLogger(),
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
            "postprocessors": postprocessors,
            "buffersize": 4194304,  # 4 MB buffer
            "continuedl": True,
            "retries": 15,
            "fragment_retries": 25,
            "file_access_retries": 15,
            "extractor_retries": 5,
            "skip_unavailable_fragments": False,
            "socket_timeout": 30,
            "concurrent_fragment_downloads": 4,
            "throttled_rate": "100K",
            "postprocessor_args": {
                "Merger": ["-c:v", "copy", "-c:a", "copy"]
            },
        }
        if extra_opts:
            options.update(extra_opts)
        if ffmpeg_path:
            options["ffmpeg_location"] = ffmpeg_path
            if "AUDIO" not in task.quality.upper():
                options["merge_output_format"] = "mp4/mkv" 
        if task.speed_limit_bps:
            options["ratelimit"] = task.speed_limit_bps

        apply_ytdl_robust_options(options)
        cookie_src = task.cookies_source
        if not cookie_src:
            try:
                from ui.browser_window import detect_platform_from_url, get_cookie_file_path
                platform = detect_platform_from_url(task.url)
                p_cookie = get_cookie_file_path(platform)
                if p_cookie.is_file() and p_cookie.stat().st_size > 50:
                    cookie_src = str(p_cookie)
                else:
                    b_cookie = get_cookie_file_path("browser")
                    if b_cookie.is_file() and b_cookie.stat().st_size > 50:
                        cookie_src = str(b_cookie)
            except Exception:
                pass

        if cookie_src:
            if Path(cookie_src).is_file():
                options["cookiefile"] = cookie_src
            elif ":" in cookie_src:
                parts = cookie_src.split(":", 1)
                options["cookiesfrombrowser"] = (parts[0], parts[1], None, None)
            else:
                options["cookiesfrombrowser"] = (cookie_src,)

        # Forward custom browser headers from extension
        if getattr(task, "http_headers", None):
            options.setdefault("http_headers", {}).update(task.http_headers)
        if getattr(task, "referer", ""):
            options["referer"] = task.referer

        # Fast-Path: IDM-Style High-Performance Multi-Segment HTTP Engine for direct files
        from app.http_engine import KNOWN_VIDEO_PLATFORMS, _download_curl_cffi_fallback
        is_social = any(domain in task.url.lower() for domain in KNOWN_VIDEO_PLATFORMS)
        if not is_social and (is_direct_file_url(task.url, task.filename) or getattr(task, "http_headers", None)):
            try:
                if download_segmented_http_task(task, self._notify, num_connections=16):
                    return
            except Exception:
                pass
            try:
                dest_dir = Path(task.destination)
                dest_dir.mkdir(parents=True, exist_ok=True)
                fn = sanitize_filename(task.filename or "video.mp4")
                if not os.path.splitext(fn)[1]:
                    fn += ".mp4"
                if _download_curl_cffi_fallback(task, dest_dir / fn, getattr(task, "http_headers", {}), self._notify):
                    return
            except Exception:
                pass
            # Reset status if fast-path failed so yt-dlp fallback can run cleanly
            with task.lock:
                task.status = DownloadStatus.DOWNLOADING
                task.error = ""
            self._notify(task)

        target_file = Path(task.destination) / "output.mp4"
        clean_title = task.filename
        reserved_final_path: Path | None = None

        try:
            Path(task.destination).mkdir(parents=True, exist_ok=True)
            with yt_dlp.YoutubeDL(options) as downloader:
                # 1. Fetch info and thumbnail first
                raw_title = ""
                info = None
                try:
                    if is_custom_site_url(task.url):
                        info = resolve_custom_media(task.url, desired_quality=task.quality)
                    elif is_direct_file_url(task.url, task.filename):
                        # Direct media file URL: skip slow generic extractor entirely
                        raw_title = task.filename or Path(urllib.parse.urlparse(task.url).path).name
                        info = None
                    elif task.filename and not task.filename.startswith("Analyzing") and not task.filename.startswith("Preparing"):
                        raw_title = task.filename
                        with task.lock:
                            task.status = DownloadStatus.DOWNLOADING
                        self._notify(task)
                        try:
                            info = downloader.extract_info(task.url, download=False)
                        except Exception:
                            # Direct movie or custom site where yt-dlp lacks extractor: proceed with provided title
                            info = None
                    else:
                        info = downloader.extract_info(task.url, download=False)
                    if info:
                        raw_title = info.get("title", "") or raw_title
                        platform, mid, creator, _ = extract_media_identity(task.url, info)
                        task.platform = platform
                        task.media_id = mid
                        if not task.creator:
                            task.creator = sanitize_creator_name(creator)
                        task.thumbnail_url = info.get("thumbnail", "")
                        if task.thumbnail_url:
                            self._cache_thumbnail(task, task.thumbnail_url)
                except Exception:
                    if task.filename and not task.filename.startswith("Analyzing"):
                        raw_title = task.filename

                if task.cancel_event.is_set():
                    raise DownloadCancelled()
                if task.pause_event.is_set():
                    raise DownloadPaused()

                # 2. Determine Creator Folder & Original Creator Title Filename
                task.creator = sanitize_creator_name(task.creator)
                creator_folder = get_creator_folder(task.destination, task.creator)

                base_name = sanitize_filename(raw_title or task.filename)
                if task.numbering is not None:
                    base_name_clean = re.sub(r"^\d{1,4}[\.\s_-]+\s*", "", base_name)
                    clean_title = f"{task.numbering:02d}. {base_name_clean or base_name}"
                else:
                    clean_title = base_name

                with task.lock:
                    task.filename = clean_title

                # 3. Check for duplicates
                existing_record = history_store.find_duplicate(
                    url=task.url,
                    platform=task.platform,
                    media_id=task.media_id,
                    creator=task.creator,
                    title=clean_title,
                    check_disk=True,
                )
                existing_disk_file = None
                if creator_folder.exists():
                    for p in creator_folder.iterdir():
                        if p.is_file() and not p.name.endswith((".part", ".tmp", ".ytdl")):
                            if p.stem.lower() == clean_title.lower():
                                existing_disk_file = p
                                break

                is_duplicate = bool(existing_record or existing_disk_file)
                existing_path_str = existing_record.saved_filepath if existing_record else (str(existing_disk_file) if existing_disk_file else "")

                # 4. Auto-number duplicates as (1), (2), etc. without showing confirmation dialog
                if is_duplicate and not task.is_duplicate_copy:
                    task.is_duplicate_copy = True

                # 5. Determine unique target path and reserve it
                ext = "mp3" if "AUDIO" in task.quality.upper() else "mp4"
                target_file = creator_folder / f"{clean_title}.{ext}"
                if task.is_duplicate_copy or is_duplicate or target_file.exists() or str(target_file.resolve()) in get_reserved_paths():
                    target_file = get_next_duplicate_filename(creator_folder, clean_title, f".{ext}")

                final_stem = target_file.stem
                reserved_final_path = target_file
                reserve_path(reserved_final_path)

                # Update yt-dlp outtmpl to target creator folder and final stem
                downloader.params["outtmpl"] = {"default": str(creator_folder / f"{final_stem}.%(ext)s")}
                with task.lock:
                    task.output_path = str(target_file)
                    task.filename = target_file.name

                # 6. Begin download
                if task.cancel_event.is_set():
                    raise DownloadCancelled()
                if task.pause_event.is_set():
                    raise DownloadPaused()
                with task.lock:
                    task.status = DownloadStatus.DOWNLOADING
                self._notify(task)
                if is_custom_site_url(task.url) and info:
                    downloader.process_ie_result(info, download=True)
                elif info is None and not is_social and is_direct_file_url(task.url):
                    # Direct media / movie link: bypass yt-dlp generic extractor
                    dest_path = Path(task.output_path) if task.output_path else None
                    if not download_segmented_http_task(task, self._notify, num_connections=8):
                        from app.http_engine import _download_curl_cffi_fallback
                        if not _download_curl_cffi_fallback(task, dest_path, getattr(task, "http_headers", {}), self._notify):
                            downloader.download([task.url])
                else:
                    try:
                        downloader.download([task.url])
                    except Exception as ig_err:
                        if "instagram.com" in task.url.lower() and "cookiefile" in options:
                            # Retry public Instagram Reels/Videos without stale cookies
                            no_cookie_opts = dict(options)
                            no_cookie_opts.pop("cookiefile", None)
                            no_cookie_opts.pop("cookiesfrombrowser", None)
                            with yt_dlp.YoutubeDL(no_cookie_opts) as dl_nc:
                                dl_nc.params["outtmpl"] = downloader.params["outtmpl"]
                                dl_nc.download([task.url])
                        else:
                            raise ig_err

            # Auto-upscale to target resolution if user specified 8K or 4K and source was smaller
            if task.output_path and Path(task.output_path).is_file():
                q_upper = task.quality.upper()
                target_h = None
                if "8K" in q_upper or "4320" in q_upper:
                    target_h = 4320
                elif "4K" in q_upper or "2160" in q_upper:
                    target_h = 2160

                if target_h:
                    try:
                        from app.converter import upscale_video_to_resolution
                        with task.lock:
                            task.status = DownloadStatus.CONVERTING
                            task.conversion_stage = f"Upscaling to {task.quality}…"
                            task.conversion_progress = 0.05
                            task.speed_bps = 0
                        self._notify(task)

                        def on_upscale_progress(pct: float, stage: str):
                            with task.lock:
                                task.status = DownloadStatus.CONVERTING
                                task.conversion_stage = stage
                                task.conversion_progress = pct
                            self._notify(task)

                        upscaled = upscale_video_to_resolution(task.output_path, target_h, on_progress=on_upscale_progress)
                        if upscaled:
                            task.output_path = upscaled
                    except Exception:
                        pass

            _stop_ticker()
            if task.delete_file_on_remove and task.output_path:
                Path(task.output_path).unlink(missing_ok=True)

            with task.lock:
                task.status = DownloadStatus.COMPLETED
                task.speed_bps = 0
                task.conversion_progress = 1.0
                if task.total:
                    task.downloaded = task.total
            self._notify(task)

            # Record in download history store
            actual_file = Path(task.output_path) if task.output_path and Path(task.output_path).is_file() else target_file
            history_store.record_completed(
                DownloadRecord(
                    platform=task.platform,
                    media_id=task.media_id,
                    canonical_url=task.url,
                    creator=task.creator,
                    title=clean_title,
                    saved_filename=actual_file.name,
                    saved_filepath=str(actual_file),
                    file_extension=actual_file.suffix,
                )
            )

        except (DownloadCancelled, DownloadPaused):
            _stop_ticker()
            with task.lock:
                task.status = DownloadStatus.PAUSED if task.pause_event.is_set() else DownloadStatus.CANCELLED
                task.speed_bps = 0
            self._notify(task)
        except Exception as error:
            _stop_ticker()
            err_str = str(error)
            if "tiktok.com" in task.url.lower() and "/shortdrama/" in task.url.lower():
                with task.lock:
                    task.status = DownloadStatus.FAILED
                    task.error = "TikTok Short Drama is login-protected. Open in Built-in Browser to capture & download."
                    task.speed_bps = 0
                self._notify(task)
                return

            # Automatic fallback for TikTok if yt-dlp gets IP-blocked or encounters format issues
            if "tiktok.com" in task.url.lower() or "douyin.com" in task.url.lower():
                try:
                    if download_tiktok_fallback(task, self._notify):
                        return
                except Exception:
                    pass

            # Automatic direct stream fallback for MovieBox, Watch-Movies, and videodownloader.site
            if is_custom_site_url(task.url):
                try:
                    if download_custom_stream_fallback(task, info, self._notify):
                        return
                except Exception:
                    pass

            # Only run raw HTTP segmented/curl_cffi file fallbacks for non-social direct file URLs
            if not is_social or is_direct_file_url(task.url, task.filename):
                try:
                    if download_segmented_http_task(task, self._notify, num_connections=16):
                        return
                except Exception:
                    pass

                try:
                    dest_dir = Path(task.destination)
                    dest_dir.mkdir(parents=True, exist_ok=True)
                    fn = sanitize_filename(task.filename or "video.mp4")
                    if not os.path.splitext(fn)[1]:
                        fn += ".mp4"
                    if _download_curl_cffi_fallback(task, dest_dir / fn, getattr(task, "http_headers", {}), self._notify):
                        return
                except Exception:
                    pass

            # Automatic cloud scraper fallback via api.seocloud.biz
            try:
                if download_seocloud_fallback(task, self._notify):
                    return
            except Exception:
                pass

            if "No video formats found" in err_str or "Unsupported URL" in err_str or "ExtractorError" in err_str:
                try:
                    from app.image_downloader import download_image_task
                    with task.lock:
                        task.status = DownloadStatus.FETCHING_INFO
                        task.error = "Checking for photos/images..."
                    self._notify(task)
                    if download_image_task(task, self._notify):
                        return
                except Exception:
                    pass

            with task.lock:
                task.status = (
                    DownloadStatus.PAUSED if task.pause_event.is_set()
                    else DownloadStatus.CANCELLED if task.cancel_event.is_set()
                    else DownloadStatus.FAILED
                )
                task.speed_bps = 0
                message = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", str(error))
                if "Requested format is not available" in message:
                    message = (
                        "Requested format is not available for this video. Try selecting 'Best Available' or another resolution."
                    )
                task.error = "Paused" if task.pause_event.is_set() else "Cancelled" if task.cancel_event.is_set() else message.replace("ERROR: ", "")
            self._notify(task)
        finally:
            if reserved_final_path:
                release_path(reserved_final_path)


class DownloadCancelled(Exception):
    """Raised from a yt-dlp progress hook to stop this download."""


class DownloadPaused(Exception):
    """Raised from a yt-dlp progress hook to preserve the partial download."""

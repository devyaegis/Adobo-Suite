"""Read a video (YouTube, TikTok, Instagram and Facebook reels) as text for Gisa: title, description and what's said.

What's said comes from the video's own captions when it has them (YouTube nearly always does). Otherwise the audio is
transcribed on this computer with faster-whisper, if it's installed. Nothing is sent anywhere but the video's site.

  pip install yt-dlp              reading video links at all
  pip install faster-whisper      transcribing videos without captions (most reels); first use downloads the model
  Tesseract (optional)            reading text shown on screen in short videos (reels that list resources as
                                  captions burned into the picture); found on PATH or in its Windows install folder
  SARSA_WHISPER_MODEL             model size (default "small": handles English, Filipino and Taglish well)
  sarsa.json "video_cookies"      a browser to borrow your log-in from ("firefox", "edge", "chrome"), for Instagram
                                  and Facebook videos that only show to signed-in people
"""
from __future__ import annotations

import difflib
import functools
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

MAX_TRANSCRIBE_S = 20 * 60          # longer videos without captions: title and description only
MAX_SCREEN_S = 3 * 60               # on-screen text is read only in short videos (reels, shorts)
SCREEN_STEP_S = 0.5                 # how often a frame is read
MAX_FRAMES = 120                    # at most this many frames are read (only frames showing a new caption count)
VIDEO_FMT = "b[height<=720]/b/bv*[height<=720]/ba/w"     # picture and sound in one small file when the site has it
AUDIO_FMT = "bestaudio[ext=m4a]/bestaudio/best"
CALL_TO_ACTION = re.compile(r"^\W*(follow|like|subscribe|share|save|comment)\b.{0,40}$", re.I)   # "Follow for more!"
WHISPER_MODEL = os.environ.get("SARSA_WHISPER_MODEL", "small")
HOSTS = ("youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com", "fb.watch")


class VideoError(RuntimeError):
    pass


def is_video(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in HOSTS):
        return False
    path = urlparse(url).path.lower()
    if "facebook.com" in host:          # only video links: reels, watch, videos, shared reels
        return bool(re.search(r"/(reel|reels|watch|videos?|share/[rv])\b", path)) or host == "fb.watch"
    if "instagram.com" in host:
        return bool(re.search(r"/(reel|reels|p|tv)/", path))
    return True


# ------------------------------------------------------------------ captions
def _vtt_text(vtt: str) -> str:
    out = []
    for line in vtt.splitlines():
        s = line.strip()
        if not s or s == "WEBVTT" or "-->" in s or s.isdigit() or re.match(r"^(Kind|Language|NOTE|STYLE)\b", s):
            continue
        s = html.unescape(re.sub(r"<[^>]+>", "", s)).strip()
        if s and (not out or out[-1] != s):          # auto captions repeat each line as it scrolls
            out.append(s)
    return " ".join(out)


def _json3_text(raw: str) -> str:
    try:
        events = json.loads(raw).get("events", [])
    except (ValueError, AttributeError):
        return ""
    parts = ["".join(seg.get("utf8", "") for seg in e.get("segs") or []) for e in events]
    return re.sub(r"\s+", " ", " ".join(p for p in parts if p.strip())).strip()


def _pick_track(info: dict) -> tuple[str, dict] | None:
    """The best caption track: made by people before automatic, the video's own language before translations."""
    lang = (info.get("language") or "").split("-")[0]
    for kind in ("subtitles", "automatic_captions"):
        tracks = {k: v for k, v in (info.get(kind) or {}).items() if v and k != "live_chat"}
        if not tracks:
            continue
        order = [k for k in tracks if k.endswith("-orig")] + ([lang] if lang in tracks else []) \
            + [k for k in tracks if k.split("-")[0] == "en"] + list(tracks)
        key = order[0]
        fmts = {f.get("ext"): f for f in tracks[key] if f.get("url")}
        for ext in ("json3", "vtt", "srv3"):
            if ext in fmts:
                return ext, fmts[ext]
        if fmts:
            return next(iter(fmts.items()))
    return None


def _captions(ydl, info: dict) -> str:
    pick = _pick_track(info)
    if not pick:
        return ""
    ext, fmt = pick
    try:
        raw = ydl.urlopen(fmt["url"]).read().decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return ""
    return _json3_text(raw) if ext == "json3" else _vtt_text(raw)


# ------------------------------------------------------------------ speech to text
def _decode(path: str):
    """16 kHz mono float32 samples. Decoded here rather than by faster-whisper, whose own decoder breaks on newer
    PyAV releases (it passes an argument they removed)."""
    try:
        import av
        import numpy as np
    except ImportError:
        return None
    chunks = []
    try:
        with av.open(path) as box:
            resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
            for frame in box.decode(audio=0):
                for out in resampler.resample(frame):
                    chunks.append(out.to_ndarray().reshape(-1))
            for out in resampler.resample(None):
                chunks.append(out.to_ndarray().reshape(-1))
    except Exception:  # noqa: BLE001
        return None
    if not chunks:
        return None
    return np.concatenate(chunks).astype(np.float32) / 32768.0

def _files(tmp: str) -> str | None:
    found = [os.path.join(tmp, f) for f in os.listdir(tmp) if f.startswith("media.")]
    return found[0] if found else None


def _download(ydl_cls, opts: dict, url: str, tmp: str) -> str | None:
    """The audio alone, for long videos and those whose picture came without sound."""
    o = dict(opts, skip_download=False, format=AUDIO_FMT, outtmpl=os.path.join(tmp, "audio.%(ext)s"))
    try:
        with ydl_cls(o) as ydl:
            ydl.download([url])
    except Exception:  # noqa: BLE001
        return None
    found = [os.path.join(tmp, f) for f in os.listdir(tmp) if f.startswith("audio.")]
    return found[0] if found else None


def _download_picked(ydl, info: dict, tmp: str) -> str | None:
    """The format already picked while reading the video's details, without asking the site again."""
    try:
        ydl.params["skip_download"] = False
        ydl.process_info(dict(info))
    except Exception:  # noqa: BLE001
        return None
    finally:
        ydl.params["skip_download"] = True
    return _files(tmp)


def _has_whisper() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


@functools.lru_cache(maxsize=1)
def _whisper():
    """Loaded once and kept: loading the model takes seconds, so each reel after the first starts right away."""
    from faster_whisper import WhisperModel
    return WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")


def _speech(path: str | None) -> str:
    if not path or not _has_whisper():
        return ""
    audio = _decode(path)
    if audio is None:
        return ""
    segments, _ = _whisper().transcribe(audio, vad_filter=True)
    return " ".join(s.text.strip() for s in segments).strip()


def _tesseract() -> str | None:
    found = shutil.which("tesseract")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")):
        exe = os.path.join(base, "Tesseract-OCR", "tesseract.exe") if base else ""
        if exe and os.path.isfile(exe):
            return exe
    return None


def _keep_lines(frames: list[list[str]]) -> list[str]:
    """One caption per frame, in order, from the readable lines each frame shows: a line the video already showed
    (OCR reads the same caption slightly differently on each frame) is left out, and so are OCR crumbs."""
    out, seen = [], []
    for lines in frames:
        new = []
        for line in lines:
            words = [w for w in line.split() if sum(c.isalnum() for c in w) >= 2]
            if not any(sum(c.isalpha() for c in w) >= 3 for w in words) or (len(words) < 2 and len(words[0]) < 5):
                continue
            text = " ".join(words)
            key = re.sub(r"[^a-z0-9]", "", text.lower())
            if any(min(len(key), len(k)) / max(len(key), len(k)) > 0.7
                   and difflib.SequenceMatcher(None, key, k).ratio() > 0.75 for k in seen[-12:]):
                continue
            seen.append(key)
            new.append(text)
        caption = " ".join(new)
        if new and not CALL_TO_ACTION.search(caption):
            out.append(caption)
    return out


def _screen_text(path: str) -> str:
    """Text burned into the picture (captions, titles, lists), read from a frame every SCREEN_STEP_S seconds.
    Only light text is kept (white or yellow, the usual caption colours): it's made black on white for Tesseract."""
    exe = _tesseract()
    if not exe:
        return ""
    try:
        import av
        import numpy as np
        from PIL import Image
    except ImportError:
        return ""
    last, prev, pngs = -SCREEN_STEP_S, None, []
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def read(png: str) -> list[str]:
        run = subprocess.run([exe, png, "-", "--psm", "6"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=30, creationflags=flags)
        return run.stdout.splitlines()

    try:
        with av.open(path) as box, tempfile.TemporaryDirectory(prefix="sarsa-frames-") as tmp:
            for frame in box.decode(video=0):
                if frame.time is None or frame.time - last < SCREEN_STEP_S or len(pngs) >= MAX_FRAMES:
                    continue
                last = frame.time
                rgb = frame.to_ndarray(format="rgb24")
                mask = (rgb[..., 0] > 215) & (rgb[..., 1] > 215)
                if mask.sum() < 150 or (prev is not None and (mask != prev).mean() < 0.004):
                    continue                                  # no light text, or the same caption as before
                prev = mask
                rows, cols = np.flatnonzero(mask.any(1)), np.flatnonzero(mask.any(0))
                crop = mask[max(rows[0] - 12, 0):rows[-1] + 13, max(cols[0] - 12, 0):cols[-1] + 13]
                png = os.path.join(tmp, f"f{len(pngs):03d}.png")
                Image.fromarray(np.where(crop, 0, 255).astype(np.uint8)).save(png)
                pngs.append(png)
            with ThreadPoolExecutor(max_workers=max(1, min(4, (os.cpu_count() or 2) // 2))) as pool:
                frames = list(pool.map(read, pngs))           # Tesseract runs as separate programs, side by side
    except Exception:  # noqa: BLE001
        return ""
    return "\n".join(f"{i}. {c}" for i, c in enumerate(_keep_lines(frames), 1))


# ------------------------------------------------------------------ the whole video
def _options(cookies: str, timeout: int, tmp: str = "") -> dict:
    o = {"quiet": True, "no_warnings": True, "noprogress": True, "skip_download": True, "noplaylist": True,
         "socket_timeout": timeout}
    if tmp:          # pick a small file with picture and sound while reading the details, in case it's needed
        o.update(format=VIDEO_FMT, outtmpl=os.path.join(tmp, "media.%(ext)s"))
    if cookies:
        o["cookiesfrombrowser"] = (cookies.strip().lower(),)
    return o


def _clean_title(title: str, uploader: str, desc: str) -> str:
    """Facebook titles look like "80K views · 1.1K reactions | <the whole caption> | <page>": keep the caption's start."""
    t = re.sub(r"^\s*[\d.,]+\s*[KMB]?\s+views?\s*·\s*[\d.,]+\s*[KMB]?\s+reactions?\s*\|\s*", "", title.strip(), flags=re.I)
    if uploader and t.endswith("| " + uploader):
        t = t[: -len(uploader) - 2].rstrip(" |")
    if len(t) > 90:
        first = re.split(r"(?<=[.!?])\s", t, maxsplit=1)[0]
        t = first if len(first) <= 90 else t[:87].rsplit(" ", 1)[0] + "…"
    return t.strip() or (desc[:80] if desc else "")


def fetch(url: str, cookies: str = "", timeout: int = 30) -> tuple[str, str]:
    """(title, text) of a video. Raises VideoError with a message you can show."""
    try:
        import yt_dlp
    except ImportError as e:
        raise VideoError("Reading videos needs yt-dlp. Install it with:  pip install yt-dlp  "
                         "(and faster-whisper for reels without captions), then restart Sarsa.") from e
    with tempfile.TemporaryDirectory(prefix="sarsa-media-") as tmp:
        try:
            with yt_dlp.YoutubeDL(_options(cookies, timeout, tmp)) as ydl:
                info = ydl.extract_info(url, download=False)
                if info.get("entries"):
                    info = next(iter(info["entries"]), None) or info
                said = _captions(ydl, info)
                duration = info.get("duration") or 0
                speech = not said and (not duration or duration <= MAX_TRANSCRIBE_S) and _has_whisper()
                screen = bool(duration) and duration <= MAX_SCREEN_S and _tesseract() is not None
                has_sound = info.get("acodec") != "none"
                # a short video is downloaded once: its picture for the screen text, its sound for the speech
                short = bool(duration) and duration <= MAX_SCREEN_S
                media = _download_picked(ydl, info, tmp) if screen or (speech and has_sound and short) else None
        except Exception as e:  # noqa: BLE001  (yt-dlp raises many kinds)
            msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
            host = urlparse(url).hostname or ""
            if (not cookies and any(h in host for h in ("instagram", "facebook"))) or re.search(r"log ?in|cookies", msg, re.I):
                raise VideoError("That video needs you to be signed in. In Settings, pick the browser you're signed in "
                                 "with (Firefox works best), or paste what the video says instead.") from e
            raise VideoError("Couldn't read that video. Check the link, or paste what it says instead.") from e
        source = "captions"
        shown = _screen_text(media) if screen and media else ""
        if speech:
            heard = _speech(media) if media and has_sound else ""
            if not (media and has_sound):          # long, or the picture came without sound: the sound alone
                heard = _speech(_download(yt_dlp.YoutubeDL, _options(cookies, timeout), url, tmp))
            if heard:
                said, source = heard, "transcribed here"
    desc = (info.get("description") or "").strip()
    title = _clean_title(info.get("title") or "", info.get("uploader") or "", desc)
    if not said and not shown and len((title + " " + desc).split()) < 15:
        raise VideoError("That video has no captions and nothing much in its description. Install faster-whisper "
                         "(pip install faster-whisper) so Sarsa can transcribe it, or paste what it says.")
    who = info.get("uploader") or info.get("channel") or ""
    parts = [f"# Video: {title}" + (f" (by {who})" if who else ""), ""]
    if desc:
        parts += ["## Description", desc, ""]
    if shown:
        parts += ["## Captions shown on screen, in order (read from the picture, may have small errors)", shown, ""]
    if said:
        parts += [f"## What the video says ({source})", said]
    elif duration > MAX_TRANSCRIBE_S:
        parts += ["(Long video without captions: only the description was read.)"]
    return title, "\n".join(parts)

"""Reading videos for "Add from a link": captions first, then on-device transcription. yt-dlp and faster-whisper are
faked here, so the test runs offline and without them installed.
Run from the sarsa folder:  python tests/video_test.py
"""
import json
import os
import sys
import tempfile
import types

os.environ.update(SARSA_HOME=tempfile.mkdtemp(), SARSA_NO_POINTER="1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sarsa import ai, server, store, videoread as vr  # noqa: E402

# ---------------------------------------------------------------- which links are videos
for u in ["https://www.youtube.com/watch?v=abc", "https://youtu.be/abc", "https://www.tiktok.com/@a/video/1",
          "https://vm.tiktok.com/x/", "https://www.instagram.com/reel/abc/", "https://www.facebook.com/reel/123",
          "https://www.facebook.com/watch/?v=1", "https://fb.watch/abc/", "https://www.facebook.com/share/r/xyz/"]:
    assert vr.is_video(u), u
for u in ["https://www.instagram.com/someone/", "https://www.facebook.com/groups/x", "https://roadmap.sh/sql",
          "https://notyoutube.com/watch"]:
    assert not vr.is_video(u), u

# ---------------------------------------------------------------- captions
vtt = "WEBVTT\nKind: captions\n\n00:00.000 --> 00:02.000\nLearn <c>SQL</c> first\n\n00:01.000 --> 00:03.000\nLearn SQL first\n" \
      "\n00:03.000 --> 00:05.000\nthen Excel &amp; Tableau\n"
assert vr._vtt_text(vtt) == "Learn SQL first then Excel & Tableau"
assert vr._json3_text(json.dumps({"events": [{"segs": [{"utf8": "Start "}, {"utf8": "with SQL"}]}, {"segs": [{"utf8": "\n"}]},
                                              {"tStartMs": 1}]})) == "Start with SQL"
info = {"language": "tl", "subtitles": {}, "automatic_captions": {
    "en": [{"ext": "vtt", "url": "u-en"}], "tl-orig": [{"ext": "vtt", "url": "u-orig"}, {"ext": "json3", "url": "u-orig3"}]}}
assert vr._pick_track(info) == ("json3", {"ext": "json3", "url": "u-orig3"}), "the video's own language, json3 first"
info["subtitles"] = {"en": [{"ext": "vtt", "url": "u-human"}]}
assert vr._pick_track(info)[1]["url"] == "u-human", "captions made by people beat automatic ones"


# ---------------------------------------------------------------- the whole fetch, with yt-dlp faked
class FakeYDL:
    info = {}
    downloads = []
    opts_seen = []

    def __init__(self, opts):
        self.opts = opts
        self.params = dict(opts)
        FakeYDL.opts_seen.append(opts)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        if isinstance(self.info, Exception):
            raise self.info
        return self.info

    def urlopen(self, url):
        return types.SimpleNamespace(read=lambda: vtt.encode())

    def process_info(self, info):          # the format picked while reading the details, downloaded
        assert self.params["skip_download"] is False
        FakeYDL.downloads.append(["picked"])
        open(self.opts["outtmpl"].replace("%(ext)s", "mp4"), "wb").close()

    def download(self, urls):
        FakeYDL.downloads.append(urls)
        open(self.opts["outtmpl"].replace("%(ext)s", "m4a"), "wb").close()


class FakeWhisper:
    def __init__(self, *a, **k):
        pass

    def transcribe(self, path, **k):
        assert path == "samples", path
        return [types.SimpleNamespace(text=" Una, mag-aral ng SQL."), types.SimpleNamespace(text=" Then Power BI.")], None


sys.modules["yt_dlp"] = types.SimpleNamespace(YoutubeDL=FakeYDL)
sys.modules["faster_whisper"] = types.SimpleNamespace(WhisperModel=FakeWhisper)
vr._decode = lambda path: "samples" if os.path.exists(path) else None
vr._tesseract = lambda: None                  # on-screen text is tested on its own below

# on-screen text: the same caption read slightly differently on many frames is kept once, OCR crumbs dropped
assert vr._keep_lines([['"| want to learn', 'Linux",', '~ ,'], ['"| want fo learn', 'Linux"'], ['I got you.'],
                       ['Linux Survival', 'Linux:Survival :', 'Ra NE'], ['KillerCoda: Linux {oundations'],
                       ['KillerCoda® Tinh foundations'], ['Practical Linux Tutorials', 'Linuxize', 'EZ'], ['Follow for.more!']]) == [
    'want to learn Linux",', "got you.", "Linux Survival", "KillerCoda: Linux {oundations",
    "Practical Linux Tutorials Linuxize"]
assert vr._clean_title("80K views · 1.1K reactions | Free Linux resources! Perfect for you | GradByte", "GradByte",
                       "") == "Free Linux resources! Perfect for you"
assert vr._clean_title("A" * 50 + " " + "b" * 50, "", "").endswith("…")

# YouTube with captions: no audio download
FakeYDL.info = {"title": "How I'd learn data analytics", "uploader": "Alex", "description": "My roadmap",
                "duration": 900, "subtitles": {"en": [{"ext": "vtt", "url": "x"}]}}
title, text = vr.fetch("https://youtu.be/abc")
assert title == "How I'd learn data analytics" and "(by Alex)" in text and "My roadmap" in text
assert "Learn SQL first then Excel & Tableau" in text and "(captions)" in text and not FakeYDL.downloads

# a reel without captions: transcribed on this computer, with the browser log-in when one is set
FakeYDL.info = {"title": "Data analyst tips", "description": "", "duration": 45, "webpage_url": "https://www.instagram.com/reel/abc/"}
title, text = vr.fetch("https://www.instagram.com/reel/abc/", cookies="Firefox")
assert "Una, mag-aral ng SQL. Then Power BI." in text and "(transcribed here)" in text
assert FakeYDL.downloads == [["picked"]], "one download, no second look-up"
assert FakeYDL.opts_seen[-1]["cookiesfrombrowser"] == ("firefox",)

# a reel whose resources are only shown on screen: the video is downloaded once, its text read with the speech
FakeYDL.downloads.clear()
vr._tesseract = lambda: "tesseract"
vr._screen_text = lambda path: "Linux Survival\nKillerCoda: Linux foundations" if os.path.exists(path) else ""
FakeYDL.info = {"title": "Learn Linux", "description": "", "duration": 9, "subtitles": {"en": [{"ext": "vtt", "url": "x"}]}}
title, text = vr.fetch("https://www.facebook.com/reel/123")
assert "## Captions shown on screen" in text and "KillerCoda: Linux foundations" in text and "(captions)" in text
assert FakeYDL.downloads == [["picked"]] and FakeYDL.opts_seen[-1]["format"].startswith("b[height")

# a long video without captions: only its sound is downloaded
FakeYDL.downloads.clear()
FakeYDL.info = {"title": "SQL in ten minutes", "description": "", "duration": 600}
title, text = vr.fetch("https://www.youtube.com/watch?v=hour")
assert FakeYDL.downloads == [["https://www.youtube.com/watch?v=hour"]] and "(transcribed here)" in text
assert FakeYDL.opts_seen[-1]["format"].startswith("bestaudio")
vr._tesseract = lambda: None

# a long video without captions isn't transcribed
FakeYDL.downloads.clear()
FakeYDL.info = {"title": "Full SQL course for beginners, 4 hours", "description": "Chapters: basics, joins, window "
                "functions, CTEs, a final project with real data and more", "duration": 4 * 3600}
title, text = vr.fetch("https://www.youtube.com/watch?v=long")
assert not FakeYDL.downloads and "only the description" in text

# errors you can act on
FakeYDL.info = Exception("ERROR: [Instagram] abc: Requested content is not available, rate-limit reached or login required")
for url in ("https://www.instagram.com/reel/abc/", "https://www.youtube.com/watch?v=x"):
    try:
        vr.fetch(url)
        raise AssertionError("should fail")
    except vr.VideoError as e:
        assert "signed in" in str(e), e
FakeYDL.info = Exception("HTTP Error 404")
try:
    vr.fetch("https://www.tiktok.com/@a/video/1")
    raise AssertionError("should fail")
except vr.VideoError as e:
    assert "Couldn't read that video" in str(e)
del sys.modules["faster_whisper"]
sys.modules["faster_whisper"] = None          # not installed: a captionless reel with no description can't be read
FakeYDL.info = {"title": "tips", "description": "", "duration": 30}
try:
    vr.fetch("https://www.tiktok.com/@a/video/2")
    raise AssertionError("should fail")
except vr.VideoError as e:
    assert "pip install faster-whisper" in str(e)
sys.modules["yt_dlp"] = None
try:
    vr.fetch("https://youtu.be/abc")
    raise AssertionError("should fail")
except vr.VideoError as e:
    assert "pip install yt-dlp" in str(e)

# ---------------------------------------------------------------- through the app: video links go to the video reader
store.ensure_home()
app = server.app
app.testing = True
c = app.test_client()
c.post("/settings", data={"notes_dirs": "", "github_user": "", "git_email": "", "video_cookies": "Firefox"})
assert store.settings()["video_cookies"] == "firefox"
assert 'value="firefox" selected' in c.get("/settings").get_data(as_text=True)
seen = {}
ai.warm = lambda *a: None
vr.fetch = lambda url, cookies="", timeout=30: (seen.update(url=url, cookies=cookies) or ("Reel", "words " * 50))
ai.chat = lambda prompt, **k: (seen.update(prompt=prompt) or json.dumps(
    {"skill": "Power BI", "goal": "", "role": "", "key_skills": [], "modules": [{"title": "Start", "lessons": ["Install it"]}]}))
html = c.post("/import", data={"url": "https://www.tiktok.com/@a/video/1"}).get_data(as_text=True)
assert seen["url"] == "https://www.tiktok.com/@a/video/1" and seen["cookies"] == "firefox"
assert "web page or video" in seen["prompt"] and "Install it (~45m)" in html
seen.clear()
c.post("/import", data={"url": "https://www.tiktok.com/@a/video/1"})
assert "url" not in seen and "prompt" in seen, "trying again reuses the reading, only Gisa runs again"
print("video_test: all checks passed")

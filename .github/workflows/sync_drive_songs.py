#!/usr/bin/env python3
"""Sync Drive-hosted MM Music songs to GitHub Pages.

Reads the song list, and for every song whose audio is still a Google
Drive file (bare ID or drive.google.com link), downloads the audio
through the proxy in small Range chunks, saves it as audio/<song-id>.<ext>
in this repo, commits it, and swaps the song entry to the Pages URL
(add a new entry, delete the old one) via the Apps Script API.
Songs already on GitHub Pages (or iTunes) are skipped. Safe to re-run.
"""
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

API = os.environ["API"]
PROXY = os.environ["PROXY"]
EDIT_KEY = os.environ["EDIT_KEY"]
PAGES_BASE = "https://mmmusic.from-mm.dev/audio/"
CHUNK = 262144


def http_get(url, headers=None, timeout=90):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.headers, r.read()


def drive_id(u):
    s = str(u or "").strip()
    m = re.search(r"/file/d/([A-Za-z0-9_-]+)", s) or re.search(r"[?&]id=([A-Za-z0-9_-]+)", s)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{10,}", s):
        return s
    return ""


def fetch_songs():
    # JSONP list via the proxy (avoids Apps Script CORS/redirect quirks).
    status, _, body = http_get(PROXY + "/?callback=x")
    text = body.decode("utf-8", "replace")
    if text.startswith("x("):
        text = text[2:]
        if text.endswith(")"):
            text = text[:-1]
    return json.loads(text).get("songs", [])


def fetch_audio(driveid):
    """Download the whole file via the proxy in Range chunks. Returns
    (bytes, ext) where ext is 'mp3' or 'm4a' from the Content-Type."""
    base = PROXY + "/audio?id=" + driveid
    start, total, parts, ctype = 0, None, [], ""
    while True:
        status, headers, chunk = http_get(
            base, {"Range": "bytes=%d-%d" % (start, start + CHUNK - 1)}
        )
        if status not in (200, 206):
            raise RuntimeError("audio fetch HTTP %d" % status)
        if not ctype:
            ctype = headers.get("Content-Type", "")
        cr = headers.get("Content-Range", "")
        m = re.search(r"/(\d+)", cr)
        if m:
            total = int(m.group(1))
        parts.append(chunk)
        start += len(chunk)
        if total is not None and start >= total:
            break
        if len(chunk) == 0:
            break
        if status == 200:
            break
    data = b"".join(parts)
    if total is not None and len(data) != total:
        raise RuntimeError("incomplete download %d/%d" % (len(data), total))
    ext = "m4a" if "mp4" in ctype or "m4a" in ctype else "mp3"
    return data, ext


def api_call(params):
    url = API + "?" + urllib.parse.urlencode(params)
    _, _, body = http_get(url)
    return json.loads(body.decode("utf-8", "replace"))


def git(*args):
    subprocess.run(["git"] + list(args), check=True)


def main():
    songs = fetch_songs()
    print("songs in feed:", len(songs))
    changed = []
    for s in songs:
        audio = str(s.get("audio") or "")
        if audio.startswith(PAGES_BASE) or "itunes.apple.com" in audio:
            continue
        did = drive_id(audio)
        if not did:
            print("skip (no drive id):", s.get("id"), s.get("title"))
            continue
        sid = str(s.get("id") or "")
        # Find an existing Pages file for this song id, if any.
        existing = [f for f in os.listdir("audio") if f.startswith(sid + ".")] if os.path.isdir("audio") else []
        if existing:
            print("already hosted:", sid, existing[0])
            continue
        print("syncing:", sid, s.get("title"), "drive:", did)
        data, ext = fetch_audio(did)
        os.makedirs("audio", exist_ok=True)
        fname = "audio/%s.%s" % (sid, ext)
        with open(fname, "wb") as f:
            f.write(data)
        print("  saved", fname, len(data), "bytes")
        changed.append((s, PAGES_BASE + fname.split("/", 1)[1]))
    if not changed:
        print("nothing to sync")
        return 0
    git("config", "user.name", "mmmusic-sync")
    git("config", "user.email", "sync@mmmusic.local")
    git("add", "audio")
    git("commit", "-m", "Auto-host %d new song(s) on GitHub Pages" % len(changed))
    # Rebase onto the latest main first: if another run (or a manual edit)
    # pushed while this run was downloading, a plain push would be rejected
    # ("fetch first") and the whole run would fail.
    git("pull", "--rebase")
    git("push")
    print("pushed audio files")
    # Swap each entry to its Pages URL (add new, delete old).
    for s, pages_url in changed:
        add = api_call({
            "action": "add", "key": EDIT_KEY,
            "title": s.get("title", ""), "artist": s.get("artist", ""),
            "cover": s.get("cover", ""), "audio": pages_url,
            "lyrics": s.get("lyrics", ""),
        })
        print("  add ->", add)
        if add.get("ok"):
            dele = api_call({"action": "del", "key": EDIT_KEY, "id": s.get("id")})
            print("  del old ->", dele)
    print("done, synced:", len(changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())

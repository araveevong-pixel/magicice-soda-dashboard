#!/usr/bin/env python3
"""
Magic Ice Soda — KOL dashboard sync (GitHub Actions, every ~30 min).

The roster and post links live in config.json ("kols"), because the client sheet
stores each post link as a hyperlink behind the text "Link Post", which the sheet's
public CSV export does not include. Each run scrapes every TikTok clip (yt-dlp cascade),
keeps the last good value if a scrape fails, and writes ONLY data/live.json and
data/history.json. index.html is never touched by CI.
"""
import json, os, re, ssl, subprocess, sys, time, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "config.json")
LIVE_PATH = os.path.join(ROOT, "data", "live.json")
HISTORY_PATH = os.path.join(ROOT, "data", "history.json")
TZ_BKK = timezone(timedelta(hours=7))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")


def log(*a):
    print(*a, flush=True)


def http_get(url, timeout=40):
    ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, context=ctx, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def gviz_csv(sheet, query=None):
    params = {"tqx": "out:csv", "sheet": sheet}
    if query:
        params["tq"] = query
    url = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq?" + urllib.parse.urlencode(params)
    return http_get(url)


def export_csv(gid):
    url = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=csv&gid={gid}"
    return http_get(url)


def rows_of(text):
    return list(csv.reader(io.StringIO(text)))


def norm(handle):
    return re.sub(r"\s+", "", str(handle or "")).lstrip("@").lower()


def parse_num(v):
    """'42.2K' -> 42200, '1.4M' -> 1400000, '฿8,000' -> 8000, '67500.0' -> 67500."""
    if v is None:
        return None
    s = str(v).strip().replace(",", "").replace("฿", "").replace(" ", "")
    if not s:
        return None
    m = re.match(r"^(-?\d+(?:\.\d+)?)([kKmM]?)$", s)
    if not m:
        return None
    n = float(m.group(1))
    suf = m.group(2).lower()
    if suf == "k":
        n *= 1_000
    elif suf == "m":
        n *= 1_000_000
    return int(round(n))


def handle_from_url(url):
    m = re.search(r"tiktok\.com/@([A-Za-z0-9._]+)", str(url or ""))
    return m.group(1) if m else None


def clean_url(url):
    u = str(url or "").strip()
    if not u:
        return ""
    if not u.startswith("http"):
        u = "https://" + u
    return u.split("?")[0]


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)



def _ytdlp(url, extra=None):
    cmd = ["yt-dlp", "--dump-json", "--no-download", "--no-warnings", "--no-playlist"]
    if extra:
        cmd += extra
    r = subprocess.run(cmd + [url], capture_output=True, text=True, timeout=90)
    if r.returncode != 0 or not r.stdout.strip():
        return None
    info = json.loads(r.stdout.splitlines()[0])
    return {
        "views": int(info.get("view_count") or 0),
        "likes": int(info.get("like_count") or 0),
        "comments": int(info.get("comment_count") or 0),
        "shares": int(info.get("repost_count") or 0),
        "saves": int(info.get("save_count") or info.get("collect_count") or 0),
        "followers": int(info.get("channel_follower_count") or 0),
        "author": info.get("uploader") or info.get("channel") or "",
        "uploaded": info.get("timestamp"),
        "thumbnail": info.get("thumbnail") or "",
        "video_url": info.get("webpage_url") or "",
        "duration": info.get("duration"),
    }


def _web_regex(url):
    html = http_get(url, timeout=30)
    def first(pats):
        for p in pats:
            m = re.search(p, html)
            if m:
                return int(m.group(1))
        return 0
    return {
        "views": first([r'"playCount"\s*:\s*(\d+)']),
        "likes": first([r'"diggCount"\s*:\s*(\d+)']),
        "comments": first([r'"commentCount"\s*:\s*(\d+)']),
        "shares": first([r'"shareCount"\s*:\s*(\d+)']),
        "saves": first([r'"collectCount"\s*:\s*"?(\d+)']),
        "followers": first([r'"followerCount"\s*:\s*(\d+)']),
    }


def scrape_video(url):
    attempts = [
        ("yt-dlp", lambda: _ytdlp(url)),
        ("yt-dlp/age", lambda: _ytdlp(url, ["--age-limit", "99"])),
        ("yt-dlp/mobile", lambda: _ytdlp(url, ["--extractor-args", "tiktok:api_hostname=api16-normal-c-useast1a.tiktokv.com"])),
        ("web", lambda: _web_regex(url)),
    ]
    for name, fn in attempts:
        try:
            d = fn()
            if d and d.get("views", 0) > 0:
                d["_method"] = name
                return d
        except Exception as e:
            log(f"     {name} failed: {str(e)[:120]}")
    return None


def scrape_profile_followers(handle):
    try:
        html = http_get(f"https://www.tiktok.com/@{handle}", timeout=30)
        m = re.search(r'"followerCount"\s*:\s*(\d+)', html)
        return int(m.group(1)) if m else None
    except Exception:
        return None




def norm(handle):
    return re.sub(r"\s+", "", str(handle or "")).lstrip("@").lower()


def main():
    no_scrape = "--no-scrape" in sys.argv
    cfg = load_json(CONFIG_PATH, {})
    prev = load_json(LIVE_PATH, {})
    prev_by_key = {k["key"]: k for k in prev.get("kols", [])}
    now = datetime.now(TZ_BKK)
    kpi_each = cfg.get("kpi_views_per_kol")
    media_each = cfg.get("media_per_kol")

    kols = []
    for i, c in enumerate(cfg.get("kols", []), 1):
        key = norm(c.get("tiktok") or c["name"])
        p = prev_by_key.get(key, {})
        post = clean_url(c.get("post_url", ""))
        k = {
            "no": i, "key": key, "handle": c["name"], "tiktok_handle": c.get("tiktok", ""),
            "category": c.get("category", "Macro KOL"),
            "profile": c.get("profile") or f"https://www.tiktok.com/@{c.get('tiktok', '')}",
            "followers": c.get("followers") or p.get("followers"),
            "budget": c.get("media", media_each), "kpi_views": c.get("kpi_views", kpi_each),
            "confirmed": True, "shipped": None, "note": "", "planned_post": "",
            "post_date_sheet": c.get("post_date", ""), "post_url": post,
            "stage": "posted" if post else "waiting",
            "stats": p.get("stats") if p.get("post_url") == post else None,
        }
        for f in ("author", "thumbnail", "video_url", "duration", "uploaded"):
            if p.get(f) and p.get("post_url") == post:
                k[f] = p[f]
        if post and not no_scrape:
            log(f"-> {c['name']}: {post}")
            d = scrape_video(post)
            if d:
                k["stats"] = {m: d.get(m, 0) for m in ("views", "likes", "comments", "shares", "saves")}
                k["stats"].update(updated=now.isoformat(timespec="minutes"), method=d.get("_method"))
                for f in ("author", "thumbnail", "video_url", "duration"):
                    if d.get(f):
                        k[f] = d[f]
                if d.get("uploaded"):
                    k["uploaded"] = datetime.fromtimestamp(d["uploaded"], TZ_BKK).isoformat(timespec="minutes")
                if d.get("followers"):
                    k["followers"] = d["followers"]
                log(f"   ok {k['stats']['views']:,} views ({d.get('_method')})")
            else:
                log("   scrape failed - keeping previous stats" if k["stats"] else "   scrape failed")
            time.sleep(1.5)
        kols.append(k)

    posted = [k for k in kols if k.get("stats")]
    tot = {m: sum(k["stats"][m] for k in posted) for m in ("views", "likes", "comments", "shares", "saves")}
    write_json(LIVE_PATH, {
        "campaign": cfg.get("title", ""), "updated": now.isoformat(timespec="minutes"),
        "source": cfg.get("sheet_url", ""), "kpi_from_sheet": {}, "sheet_budget": {},
        "totals": {**tot, "kols": len(kols), "posted": len(posted)}, "kols": kols,
    })

    hist = load_json(HISTORY_PATH, [])
    point = {"t": now.isoformat(timespec="minutes"), "views": tot["views"],
             "eng": tot["likes"] + tot["comments"] + tot["shares"] + tot["saves"], "posted": len(posted)}
    if hist and hist[-1]["views"] == point["views"] and hist[-1]["posted"] == point["posted"]:
        hist[-1]["t"] = point["t"]
    elif not no_scrape or not hist:
        hist.append(point)
    clean, best = [], 0
    for p_ in hist:
        if best >= 4 and p_.get("posted", 0) < best / 2:
            continue
        best = max(best, p_.get("posted", 0))
        clean.append(p_)
    write_json(HISTORY_PATH, clean[-1500:])
    log(f"Done: {len(posted)}/{len(kols)} posted - {tot['views']:,} views")


if __name__ == "__main__":
    main()

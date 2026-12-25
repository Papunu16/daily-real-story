#!/usr/bin/env python3
"""
Daily Real Story - static site generator.

Reads every editions/YYYY-MM-DD.json file (newest first) and writes:
  site/index.html                 latest edition
  site/editions/YYYY-MM-DD.html   one page per edition
  site/archive.html               archive index
  site/styles.css, site/app.js, site/netlify.toml
  site/assets/**                  copied from ./assets (images, etc.)
Also writes ./netlify.toml ([build] publish = "site") if it does not exist.

Standard library only.  Usage:  python3 build_site.py
"""

import datetime as dt
import html
import json
import re
import shutil
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
EDITIONS_DIR = ROOT / "editions"
ASSETS_DIR = ROOT / "assets"
SITE_DIR = ROOT / "site"

SITE_NAME = "Daily Real Story"
TAGLINE = "The Top 10 Stories That Matter — Without the Spin"
CATEGORIES = ["Politics", "Business", "Finance", "Entertainment", "Sports", "Technology", "Culture"]
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

warnings = []


def warn(msg):
    warnings.append(msg)
    print("WARNING: " + msg, file=sys.stderr)


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #

def load_editions():
    editions = []
    if not EDITIONS_DIR.is_dir():
        return editions
    for path in EDITIONS_DIR.glob("*.json"):
        if not DATE_RE.match(path.stem):
            warn(f"skipping {path.name}: filename is not YYYY-MM-DD.json")
            continue
        try:
            dt.date.fromisoformat(path.stem)
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            warn(f"skipping {path.name}: {exc}")
            continue
        if isinstance(data, list):
            data = {"stories": data}
        if not isinstance(data, dict):
            warn(f"skipping {path.name}: top level must be an object or a list")
            continue
        stories = data.get("stories") or []
        if not isinstance(stories, list):
            warn(f"skipping {path.name}: 'stories' must be a list")
            continue
        clean = [dict(s) for s in stories if isinstance(s, dict) and text(s, "headline")]
        if len(clean) != len(stories):
            warn(f"{path.name}: dropped {len(stories) - len(clean)} entries without a headline")
        for i, s in enumerate(clean, 1):
            try:
                s["_rank"] = int(s.get("rank", i))
            except (TypeError, ValueError):
                s["_rank"] = i
        clean.sort(key=lambda s: s["_rank"])
        editions.append({"date": path.stem, "meta": data, "stories": clean})
    editions.sort(key=lambda e: e["date"], reverse=True)
    return editions


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def esc(value):
    return html.escape(str(value if value is not None else ""), quote=True)


def text(story, key):
    v = story.get(key)
    if v is None:
        return ""
    if isinstance(v, list):
        v = "\n\n".join(str(x) for x in v)
    return str(v).strip()


def paragraphs(value):
    parts = [p.strip() for p in re.split(r"\n\s*\n", value) if p.strip()]
    return "".join(f"<p>{esc(p)}</p>" for p in parts)


def long_date(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d:%A}, {d:%B} {d.day}, {d.year}"


def short_date(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d:%b} {d.day}, {d.year}"


def safe_url(url):
    url = (url or "").strip()
    if not url:
        return ""
    if url.startswith("//"):
        return "https:" + url
    scheme = urlparse(url).scheme.lower()
    if scheme in ("http", "https", "") and ":" not in url.split("/")[0]:
        return url
    if scheme in ("http", "https"):
        return url
    return ""


def norm_category(cat):
    cat = (cat or "").strip()
    for c in CATEGORIES:
        if c.lower() == cat.lower():
            return c
    if cat.lower() == "tech":
        return "Technology"
    return cat.title() if cat else "News"


def asset_path(ref, prefix):
    """Resolve an image reference. Remote URLs pass through; local paths are made
    relative to the page and checked for existence (missing -> no image)."""
    ref = (ref or "").strip()
    if not ref:
        return ""
    if ref.startswith("data:image/"):
        return ref
    if re.match(r"^(https?:)?//", ref, re.I):
        return safe_url(ref)
    rel = ref.lstrip("/")
    if rel.startswith("./"):
        rel = rel[2:]
    candidates = [rel]
    if not rel.startswith("assets/"):
        candidates += ["assets/" + rel, "assets/images/" + rel]
    for c in candidates:
        if ".." not in Path(c).parts and (ROOT / c).is_file():
            return prefix + c
    warn(f"image not found on disk: {ref} (story rendered without image)")
    return ""


def video_embed(url):
    """Return ('iframe', src), ('video', src), ('link', url) or None."""
    url = safe_url(url)
    if not url:
        return None
    p = urlparse(url)
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if host in ("youtube.com", "m.youtube.com", "youtube-nocookie.com"):
        vid = ""
        if p.path == "/watch":
            vid = parse_qs(p.query).get("v", [""])[0]
        else:
            m = re.match(r"^/(embed|shorts|live)/([\w-]+)", p.path)
            if m:
                vid = m.group(2)
        if re.match(r"^[\w-]{6,20}$", vid):
            return ("iframe", f"https://www.youtube-nocookie.com/embed/{vid}")
    if host == "youtu.be":
        vid = p.path.strip("/").split("/")[0]
        if re.match(r"^[\w-]{6,20}$", vid):
            return ("iframe", f"https://www.youtube-nocookie.com/embed/{vid}")
    if host in ("vimeo.com", "player.vimeo.com"):
        m = re.search(r"(\d{6,12})", p.path)
        if m:
            return ("iframe", f"https://player.vimeo.com/video/{m.group(1)}")
    if re.search(r"\.(mp4|webm|ogv|ogg|mov)(\?.*)?$", p.path, re.I):
        return ("video", url)
    if not p.scheme and not p.netloc:
        return ("video", url)
    return ("link", url)


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #

IMG_ONERROR = ("this.onerror=null;var f=this.closest('.story-media');var s=this.closest('.story');"
               "if(f){f.remove();}if(s){s.classList.add('no-media');}")


def media_html(story, prefix, hero=False):
    video = text(story, "video_url")
    image = asset_path(text(story, "image_url") or text(story, "image"), prefix)
    alt = esc(text(story, "image_alt") or text(story, "headline"))
    credit = text(story, "image_credit")

    if video:
        kind = video_embed(video)
        if kind and kind[0] == "iframe":
            return (f'<div class="story-media story-video"><iframe src="{esc(kind[1])}" '
                    f'title="{esc(text(story, "headline"))}" loading="lazy" '
                    'allow="accelerometer; clipboard-write; encrypted-media; gyroscope; picture-in-picture" '
                    'referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe></div>')
        if kind and kind[0] == "video":
            src = kind[1]
            if not re.match(r"^(https?:)?//", src):
                src = prefix + src.lstrip("/")
            poster = f' poster="{esc(image)}"' if image else ""
            return (f'<div class="story-media story-video"><video controls preload="metadata" playsinline{poster}>'
                    f'<source src="{esc(src)}"></video></div>')
    if image:
        cap = f'<figcaption>{esc(credit)}</figcaption>' if credit else ""
        return (f'<figure class="story-media"><img src="{esc(image)}" alt="{alt}" '
                f'loading="{"eager" if hero else "lazy"}" decoding="async" onerror="{IMG_ONERROR}">{cap}</figure>')
    return ""


def story_html(story, prefix, hero=False):
    rank = story["_rank"]
    cat = norm_category(text(story, "category"))
    cat_slug = re.sub(r"[^a-z0-9]+", "-", cat.lower()).strip("-")
    headline = text(story, "headline")
    src_name = text(story, "source_name")
    src_url = safe_url(text(story, "source_url"))
    tldr = text(story, "tldr")
    analysis = text(story, "analysis")
    real = text(story, "real_story_angle") or text(story, "real_story")
    is_slant = text(story, "angle_type").lower().replace("-", "_").replace(" ", "_") == "media_slant"
    label = "Media Slant" if is_slant else "The Real Story"
    sub = "How the coverage is being framed" if is_slant else "What the coverage is leaving out"

    media = media_html(story, prefix, hero)
    extra_video = ""
    if text(story, "video_url"):
        kind = video_embed(text(story, "video_url"))
        if kind and kind[0] == "link":
            extra_video = (f'<p class="video-link"><a href="{esc(kind[1])}" target="_blank" '
                           'rel="noopener noreferrer">Watch video →</a></p>')

    if src_url:
        source = (f'<a class="source-link" href="{esc(src_url)}" target="_blank" rel="noopener noreferrer">'
                  f'Read full story at {esc(src_name or "the source")} <span aria-hidden="true">→</span></a>')
        head_open = f'<a href="{esc(src_url)}" target="_blank" rel="noopener noreferrer">'
        head_close = "</a>"
    else:
        source = f'<span class="source-link source-plain">Source: {esc(src_name)}</span>' if src_name else ""
        head_open = head_close = ""

    htag = "h2" if hero else "h3"
    cls = "story story-hero" if hero else "story story-card"
    if not media:
        cls += " no-media"
    rank_label = f"Top Story · #{rank}" if hero else f"#{rank}"

    out = [f'<article class="{cls}" data-category="{esc(cat)}" id="story-{rank}">',
           '<div class="story-head"><div class="story-kicker">'
           f'<span class="rank">{esc(rank_label)}</span>'
           f'<span class="cat-pill cat-{esc(cat_slug)}">{esc(cat)}</span></div>'
           f'<{htag} class="story-headline">{head_open}{esc(headline)}{head_close}</{htag}>'
           + (f'<div class="story-source">{source}</div>' if source else "") + '</div>']
    if media:
        out.append(media)
    out.append('<div class="story-body">')
    if tldr:
        out.append(f'<div class="tldr"><span class="tldr-label">TL;DR</span><p>{esc(tldr)}</p></div>')
    if analysis:
        out.append(f'<div class="analysis"><h4 class="section-label">Analysis</h4>{paragraphs(analysis)}</div>')
    if real:
        out.append(f'<aside class="real-story{" slant" if is_slant else ""}">'
                   f'<div class="real-story-label">{esc(label)}<span class="real-story-sub">{esc(sub)}</span></div>'
                   f'<div class="real-story-text">{paragraphs(real)}</div></aside>')
    if extra_video:
        out.append(extra_video)
    if source and not src_url:
        out.append(f'<div class="story-foot">{source}</div>')
    out.append("</div></article>")
    return "\n".join(out)


def filter_bar(stories):
    if not stories:
        return ""
    present = {norm_category(text(s, "category")) for s in stories}
    ordered = CATEGORIES + sorted(present - set(CATEGORIES))
    btns = ['<button class="filter-btn is-active" type="button" data-filter="all" aria-pressed="true">All'
            f'<span class="filter-count">{len(stories)}</span></button>']
    for c in ordered:
        n = sum(1 for s in stories if norm_category(text(s, "category")) == c)
        btns.append(f'<button class="filter-btn{" is-empty" if n == 0 else ""}" type="button" '
                    f'data-filter="{esc(c)}" aria-pressed="false">{esc(c)}<span class="filter-count">{n}</span></button>')
    return ('<nav class="filter-bar" aria-label="Filter stories by category"><div class="wrap filter-inner">'
            + "".join(btns) + "</div></nav>")


def masthead(prefix, active, date_iso=None, issue_no=None):
    if date_iso:
        meta = f'<span class="mast-date">{esc(long_date(date_iso))}</span>'
        if issue_no:
            meta += f'<span class="mast-sep">·</span><span class="mast-issue">Edition No. {issue_no}</span>'
    else:
        meta = '<span class="mast-date">Archive</span>' if active == "archive" else ""

    def navlink(href, lbl, key):
        cur = ' aria-current="page"' if key == active else ""
        return f'<a href="{prefix}{href}"{cur}>{lbl}</a>'

    return f"""<header class="masthead">
  <div class="mast-top"><div class="wrap mast-top-inner">
    <span class="mast-top-left">Politics · Business · Finance · Entertainment · Sports · Technology · Culture</span>
    <nav class="mast-nav" aria-label="Site">{navlink("index.html", "Today", "today")}{navlink("archive.html", "Archive", "archive")}</nav>
  </div></div>
  <div class="wrap mast-main">
    <h1 class="mast-h1"><a class="mast-title" href="{prefix}index.html">Daily Real Story</a></h1>
    <p class="mast-tagline">{esc(TAGLINE)}</p>
    <div class="mast-rule"><div class="mast-meta">{meta}</div></div>
  </div>
</header>"""


def footer(prefix, editions, current_date=None):
    recent = [e for e in editions if e["date"] != current_date][:5]
    links = "".join(f'<li><a href="{prefix}editions/{e["date"]}.html">{esc(short_date(e["date"]))}</a></li>'
                    for e in recent)
    recent_block = f'<ul class="foot-recent">{links}</ul>' if links else ""
    year = dt.date.today().year
    return f"""<footer class="site-footer"><div class="wrap foot-inner">
  <div class="foot-brand">
    <a class="foot-title" href="{prefix}index.html">Daily Real Story</a>
    <p>Updated every morning. Ten stories, the context behind them, and what the coverage leaves out.</p>
  </div>
  <div class="foot-links">
    <h2>Archive</h2>
    <ul><li><a href="{prefix}archive.html">All editions →</a></li></ul>
    {recent_block}
  </div>
  <p class="foot-note">© {year} Daily Real Story. Headlines link to original reporting from the named sources. Analysis and “The Real Story” commentary are editorial opinion.</p>
</div></footer>"""


def page(title, body, prefix, description):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="color-scheme" content="light">
<meta name="theme-color" content="#F8F7F4">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:type" content="website">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,500;0,6..72,600;0,6..72,700;1,6..72,400&amp;family=Inter:wght@400;500;600;700;800&amp;display=swap" rel="stylesheet">
<link rel="stylesheet" href="{prefix}styles.css">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' fill='%239B2226'/%3E%3Ctext x='16' y='23' font-family='Georgia,serif' font-size='20' font-weight='700' fill='%23F8F7F4' text-anchor='middle'%3ER%3C/text%3E%3C/svg%3E">
<script src="{prefix}app.js" defer></script>
</head>
<body>
<a class="skip-link" href="#main">Skip to stories</a>
{body}
</body>
</html>
"""


def edition_body(edition, editions, prefix, is_home):
    stories = edition["stories"]
    idx = editions.index(edition)
    issue_no = len(editions) - idx
    newer = editions[idx - 1] if idx > 0 else None
    older = editions[idx + 1] if idx + 1 < len(editions) else None

    parts = [masthead(prefix, "today" if is_home else "edition", edition["date"], issue_no),
             filter_bar(stories), '<main id="main" class="wrap">']

    intro = text(edition["meta"], "intro") or text(edition["meta"], "summary")
    if not is_home:
        parts.append(f'<p class="edition-banner">Archive edition · <a href="{prefix}index.html">Go to today’s edition →</a></p>')
    if intro:
        parts.append(f'<p class="edition-intro">{esc(intro)}</p>')

    if not stories:
        parts.append('<p class="empty-note">No stories are listed for this edition.</p>')
    else:
        parts.append(story_html(stories[0], prefix, hero=True))
        if len(stories) > 1:
            parts.append('<section class="stories-grid" aria-label="Stories 2 to %d">' % len(stories))
            parts.extend(story_html(s, prefix) for s in stories[1:])
            parts.append("</section>")
        parts.append('<p class="filter-empty" hidden>No stories in this category in this edition. '
                     '<button type="button" class="link-btn" data-filter="all">Show all stories</button></p>')

    if len(editions) > 1 or not is_home:
        nav = []
        if older:
            nav.append(f'<a class="pager-prev" href="{prefix}editions/{older["date"]}.html" rel="prev">← {esc(short_date(older["date"]))}</a>')
        else:
            nav.append("<span></span>")
        nav.append(f'<a class="pager-archive" href="{prefix}archive.html">All editions</a>')
        if newer:
            target = f"{prefix}index.html" if newer is editions[0] else f'{prefix}editions/{newer["date"]}.html'
            nav.append(f'<a class="pager-next" href="{target}" rel="next">{esc(short_date(newer["date"]))} →</a>')
        else:
            nav.append("<span></span>")
        parts.append('<nav class="pager" aria-label="Edition navigation">' + "".join(nav) + "</nav>")

    parts.append("</main>")
    parts.append(footer(prefix, editions, edition["date"]))
    return "\n".join(parts)


def empty_home():
    return "\n".join([
        masthead("", "today"),
        '<main id="main" class="wrap"><section class="empty-note"><h2>First edition coming soon</h2>'
        "<p>The first Daily Real Story edition will be published here shortly.</p></section></main>",
        footer("", []),
    ])


def archive_body(editions):
    parts = [masthead("", "archive"), '<main id="main" class="wrap archive-main">',
             '<h2 class="archive-title">Archive</h2>',
             '<p class="archive-sub">Every Daily Real Story edition, newest first.</p>']
    if not editions:
        parts.append('<p class="empty-note">No editions have been published yet.</p>')
    by_month = {}
    for i, e in enumerate(editions):
        key = dt.date.fromisoformat(e["date"]).strftime("%B %Y")
        by_month.setdefault(key, []).append((i, e))
    for month, items in by_month.items():
        parts.append(f'<section class="archive-month"><h3>{esc(month)}</h3><ul class="archive-list">')
        for i, e in items:
            href = "index.html" if i == 0 else f'editions/{e["date"]}.html'
            stories = e["stories"]
            lead = esc(text(stories[0], "headline")) if stories else "—"
            cats = []
            for s in stories:
                c = norm_category(text(s, "category"))
                if c not in cats:
                    cats.append(c)
            d = dt.date.fromisoformat(e["date"])
            latest = ' <span class="archive-latest">Latest</span>' if i == 0 else ""
            parts.append(
                f'<li class="archive-item"><a href="{href}">'
                f'<span class="archive-date"><span class="archive-day">{d.day}</span>'
                f'<span class="archive-dow">{d:%a}</span></span>'
                f'<span class="archive-info"><span class="archive-lead">{lead}</span>'
                f'<span class="archive-meta">{len(stories)} stories · {esc(", ".join(cats))}{latest}</span></span>'
                '<span class="archive-arrow" aria-hidden="true">→</span></a></li>')
        parts.append("</ul></section>")
    parts.append("</main>")
    parts.append(footer("", editions))
    return "\n".join(parts)

# --------------------------------------------------------------------------- #
# Static assets
# --------------------------------------------------------------------------- #

CSS = r"""/* Daily Real Story — generated by build_site.py */
:root{
  --bg:#F8F7F4; --bg-alt:#F1EFEA; --ink:#141414; --slate:#5B6470;
  --rule:#D9D5CC; --accent:#9B2226; --accent-dark:#7A1A1D; --accent-tint:#F6EBE9; --card:#FFFFFF;
  --serif:"Newsreader","Playfair Display",Georgia,"Times New Roman",serif;
  --sans:"Inter",system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  --maxw:1180px;
}
*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);font-size:17px;line-height:1.6;
  -webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}
img,video,iframe{max-width:100%;display:block}
a{color:inherit}
a:focus-visible,button:focus-visible{outline:2px solid var(--accent);outline-offset:3px}
[hidden]{display:none !important}
.wrap{max-width:var(--maxw);margin:0 auto;padding-left:24px;padding-right:24px}
.skip-link{position:absolute;left:-9999px;top:0;background:var(--ink);color:#fff;padding:8px 14px;z-index:10}
.skip-link:focus{left:8px;top:8px}

/* Masthead */
.mast-top{border-bottom:1px solid var(--rule);font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--slate)}
.mast-top-inner{display:flex;justify-content:space-between;align-items:center;gap:16px;padding-top:9px;padding-bottom:9px}
.mast-nav{display:flex;gap:18px;flex-shrink:0}
.mast-nav a{text-decoration:none;font-weight:600;color:var(--ink);padding-bottom:2px}
.mast-nav a[aria-current="page"]{color:var(--accent);border-bottom:2px solid var(--accent)}
.mast-main{text-align:center;padding-top:30px}
.mast-h1{margin:0;font-size:inherit;font-weight:inherit;line-height:1}
.mast-title{display:inline-block;font-family:var(--serif);font-weight:700;font-size:clamp(38px,7.2vw,84px);
  line-height:1;letter-spacing:.015em;text-transform:uppercase;text-decoration:none;color:var(--ink)}
.mast-tagline{margin:12px 0 0;font-family:var(--serif);font-style:italic;font-size:clamp(16px,2vw,20px);color:var(--slate)}
.mast-rule{margin-top:22px;border-top:3px double var(--ink);border-bottom:1px solid var(--ink);padding:7px 0}
.mast-meta{font-size:12.5px;letter-spacing:.1em;text-transform:uppercase;font-weight:600;
  display:flex;justify-content:center;gap:10px;flex-wrap:wrap;min-height:1.2em}
.mast-sep{color:var(--accent)}
.mast-issue{color:var(--slate);font-weight:500}

/* Filter bar */
.filter-bar{border-bottom:1px solid var(--rule);background:rgba(248,247,244,.96);position:sticky;top:0;z-index:5;
  backdrop-filter:saturate(1.2) blur(4px)}
.filter-inner{display:flex;gap:6px;overflow-x:auto;padding-top:10px;padding-bottom:10px;scrollbar-width:none}
.filter-inner::-webkit-scrollbar{display:none}
.filter-btn{flex:0 0 auto;font:600 12.5px/1 var(--sans);letter-spacing:.07em;text-transform:uppercase;color:var(--slate);
  background:transparent;border:1px solid transparent;border-radius:2px;padding:8px 12px;cursor:pointer;
  transition:color .15s,border-color .15s,background .15s}
.filter-btn:hover{color:var(--ink);border-color:var(--rule)}
.filter-btn.is-active{color:#fff;background:var(--ink);border-color:var(--ink)}
.filter-btn.is-empty:not(.is-active){opacity:.45}
.filter-count{margin-left:6px;font-weight:500;opacity:.6;font-size:11px}
.filter-empty{text-align:center;color:var(--slate);padding:48px 0;font-family:var(--serif);font-size:20px}
.link-btn{background:none;border:0;padding:0;font:inherit;color:var(--accent);text-decoration:underline;cursor:pointer}

/* Main */
main{padding-top:34px;padding-bottom:56px}
.edition-banner{margin:0 0 22px;font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:var(--slate)}
.edition-banner a{color:var(--accent);font-weight:600;text-decoration:none}
.edition-intro{font-family:var(--serif);font-size:21px;line-height:1.5;max-width:760px;margin:0 0 30px;color:#2a2a2a}
.empty-note{text-align:center;padding:60px 0;color:var(--slate)}
.empty-note h2{font-family:var(--serif);color:var(--ink);font-weight:600}

/* Stories — shared */
.story{background:var(--card);border:1px solid var(--rule)}
.story-kicker{display:flex;align-items:center;gap:10px;margin-bottom:12px}
.rank{font-family:var(--serif);font-weight:700;font-size:15px;letter-spacing:.06em;text-transform:uppercase;color:var(--ink)}
.cat-pill{display:inline-block;font-size:11px;font-weight:700;letter-spacing:.11em;text-transform:uppercase;
  color:var(--accent);border:1px solid var(--accent);padding:3px 8px 2px;border-radius:2px;line-height:1.2}
.story-headline{font-family:var(--serif);font-weight:600;letter-spacing:-.005em;margin:0;color:var(--ink)}
.story-headline a{text-decoration:none}
.story-headline a:hover{text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:4px}
.story-source{margin-top:10px}
.source-link{font-size:13px;font-weight:600;letter-spacing:.03em;color:var(--slate);text-decoration:none;border-bottom:1px solid var(--rule)}
a.source-link:hover{color:var(--accent);border-color:var(--accent)}
.source-plain{border:0}
.story-media{margin:0;background:var(--bg-alt);overflow:hidden;position:relative}
.story-media img{width:100%;height:100%;object-fit:cover;aspect-ratio:16/9}
.story-media figcaption{position:absolute;right:0;bottom:0;background:rgba(20,20,20,.7);color:#fff;font-size:10.5px;
  letter-spacing:.04em;padding:2px 7px}
.story-video{aspect-ratio:16/9;background:#000}
.story-video iframe,.story-video video{position:absolute;inset:0;width:100%;height:100%;border:0}
.video-link a{color:var(--accent);font-weight:600;font-size:14px}

.tldr{display:flex;gap:14px;align-items:flex-start;background:var(--bg-alt);border-top:1px solid var(--rule);
  border-bottom:1px solid var(--rule);padding:12px 16px;margin:0 0 18px}
.tldr-label{flex:0 0 auto;font-size:11px;font-weight:800;letter-spacing:.14em;color:#fff;background:var(--ink);
  padding:4px 7px 3px;border-radius:2px;margin-top:3px}
.tldr p{margin:0;font-weight:500;font-size:16px;line-height:1.5}
.section-label{margin:0 0 6px;font-size:11px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:var(--slate)}
.analysis p{margin:0 0 10px;font-size:16.5px;line-height:1.65;color:#232323}
.analysis p:last-child{margin-bottom:0}

.real-story{margin-top:20px;border-left:4px solid var(--accent);background:var(--accent-tint);padding:14px 18px 15px}
.real-story-label{font-size:12px;font-weight:800;letter-spacing:.16em;text-transform:uppercase;color:var(--accent);
  display:flex;flex-wrap:wrap;align-items:baseline;gap:10px;margin-bottom:6px}
.real-story-sub{font-family:var(--serif);font-style:italic;font-weight:400;font-size:13.5px;letter-spacing:0;
  text-transform:none;color:var(--slate)}
.real-story-text p{margin:0 0 8px;font-size:16px;line-height:1.6;color:var(--ink)}
.real-story-text p:last-child{margin:0}
.story-foot{margin-top:16px}

/* Hero */
.story-hero{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);
  grid-template-areas:"head media" "body body";margin-bottom:40px;border-top:3px solid var(--ink)}
.story-hero.no-media{grid-template-columns:minmax(0,1fr);grid-template-areas:"head" "body"}
.story-hero .story-head{grid-area:head;padding:30px 34px 24px;display:flex;flex-direction:column;justify-content:center}
.story-hero .story-media{grid-area:media;border-left:1px solid var(--rule);display:flex;flex-direction:column;justify-content:center;background:var(--ink)}
.story-hero .story-media img{width:100%;height:auto;aspect-ratio:16/10;object-fit:cover;object-position:center 20%}
.story-hero .story-body{grid-area:body;padding:24px 34px 32px;border-top:1px solid var(--rule);display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:24px;align-items:start}
.story-hero .story-body .tldr{grid-column:1 / -1;margin-bottom:0}
.story-hero .story-body .real-story{margin-top:0}
.story-hero .story-headline{font-size:clamp(30px,3.6vw,46px);line-height:1.08}
.story-hero .rank{color:var(--accent)}
.story-hero.no-media .story-head,.story-hero.no-media .story-body{max-width:880px}

/* Cards */
.stories-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:26px}
.story-card{display:flex;flex-direction:column;border-top:2px solid var(--ink)}
.story-card .story-head{padding:20px 22px 16px}
.story-card .story-headline{font-size:25px;line-height:1.15}
.story-card .story-media{border-top:1px solid var(--rule);border-bottom:1px solid var(--rule)}
.story-card .story-body{padding:18px 22px 22px;display:flex;flex-direction:column;flex:1}
.story-card .story-foot{margin-top:auto;padding-top:16px}
.story-card .tldr{margin-left:-22px;margin-right:-22px;padding-left:22px;padding-right:22px;flex-direction:column;gap:6px}
.story-card .tldr-label{align-self:flex-start;margin-top:0}

/* Pager */
.pager{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-top:44px;padding-top:18px;
  border-top:3px double var(--ink);font-size:14px;font-weight:600}
.pager a{text-decoration:none}
.pager a:hover{color:var(--accent)}
.pager-archive{letter-spacing:.08em;text-transform:uppercase;font-size:12px;color:var(--slate)}

/* Archive */
.archive-main{max-width:900px}
.archive-title{font-family:var(--serif);font-weight:600;font-size:clamp(34px,5vw,52px);margin:0 0 4px}
.archive-sub{margin:0 0 30px;color:var(--slate);font-family:var(--serif);font-style:italic;font-size:19px}
.archive-month{margin-bottom:34px}
.archive-month h3{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--slate);
  border-bottom:2px solid var(--ink);padding-bottom:8px;margin:0}
.archive-list{list-style:none;margin:0;padding:0}
.archive-item a{display:flex;align-items:center;gap:20px;padding:16px 4px;border-bottom:1px solid var(--rule);text-decoration:none}
.archive-item a:hover{background:var(--bg-alt)}
.archive-item a:hover .archive-lead{color:var(--accent)}
.archive-date{flex:0 0 60px;text-align:center;border-right:1px solid var(--rule);padding-right:14px}
.archive-day{display:block;font-family:var(--serif);font-size:28px;font-weight:600;line-height:1}
.archive-dow{display:block;font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--slate);margin-top:3px}
.archive-info{flex:1;min-width:0}
.archive-lead{display:block;font-family:var(--serif);font-size:21px;line-height:1.25;font-weight:500}
.archive-meta{display:block;font-size:12.5px;color:var(--slate);margin-top:4px}
.archive-latest{margin-left:8px;color:var(--accent);font-weight:700;letter-spacing:.1em;text-transform:uppercase;font-size:10.5px}
.archive-arrow{color:var(--slate);font-size:18px}

/* Footer */
.site-footer{border-top:3px double var(--ink);background:var(--bg-alt);padding:36px 0 30px;font-size:14px;color:var(--slate)}
.foot-inner{display:grid;grid-template-columns:2fr 1fr;gap:28px 40px}
.foot-title{font-family:var(--serif);font-weight:700;font-size:24px;text-transform:uppercase;letter-spacing:.02em;
  color:var(--ink);text-decoration:none}
.foot-brand p{margin:8px 0 0;max-width:460px}
.foot-links h2{margin:0 0 8px;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--ink)}
.foot-links ul{list-style:none;margin:0;padding:0}
.foot-links li{margin:0 0 4px}
.foot-links a{text-decoration:none}
.foot-links a:hover{color:var(--accent)}
.foot-recent{margin-top:8px !important;padding-top:8px !important;border-top:1px solid var(--rule)}
.foot-note{grid-column:1/-1;margin:6px 0 0;padding-top:16px;border-top:1px solid var(--rule);font-size:12.5px}

.is-hidden{display:none !important}

/* Responsive */
@media (max-width:1024px){
  .stories-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media (max-width:860px){
  .story-hero{grid-template-columns:minmax(0,1fr);grid-template-areas:"head" "media" "body"}
  .story-hero .story-media{border-left:0;border-top:1px solid var(--rule);border-bottom:1px solid var(--rule)}
  .story-hero .story-media img{aspect-ratio:16/9;min-height:0;height:auto}
  .story-hero .story-head{padding:24px 22px 16px}
  .story-hero .story-body{padding:20px 22px 26px;border-top:0;display:block}
  .story-hero .story-body .tldr{margin-bottom:18px}
  .story-hero .story-body .real-story{margin-top:20px}
}
@media (max-width:680px){
  body{font-size:16px}
  .wrap{padding-left:16px;padding-right:16px}
  .mast-top-left{display:none}
  .mast-top-inner{justify-content:flex-end}
  .mast-main{padding-top:22px}
  main{padding-top:22px}
  .stories-grid{grid-template-columns:minmax(0,1fr);gap:20px}
  .filter-bar{position:static}
  .foot-inner{grid-template-columns:1fr}
  .archive-lead{font-size:19px}
  .story-card .story-headline{font-size:24px}
}
@media print{
  .filter-bar,.pager,.mast-nav{display:none}
  .story{break-inside:avoid}
}
"""

JS = r"""/* Daily Real Story — category filter + image fallback. Generated by build_site.py */
(function () {
  "use strict";

  // If an image fails to load, remove its figure so no broken-image icon shows.
  document.addEventListener("error", function (e) {
    var t = e.target;
    if (t && t.tagName === "IMG") {
      var fig = t.closest(".story-media");
      var story = t.closest(".story");
      if (fig) fig.remove();
      if (story && !story.querySelector(".story-media")) story.classList.add("no-media");
    }
  }, true);

  function init() {
    // Catch images that already failed before this script ran.
    Array.prototype.forEach.call(document.querySelectorAll(".story-media img"), function (img) {
      if (img.complete && img.naturalWidth === 0) {
        var fig = img.closest(".story-media");
        var story = img.closest(".story");
        if (fig) fig.remove();
        if (story) story.classList.add("no-media");
      }
    });

    var buttons = Array.prototype.slice.call(document.querySelectorAll("[data-filter]"));
    var stories = Array.prototype.slice.call(document.querySelectorAll(".story[data-category]"));
    var empty = document.querySelector(".filter-empty");
    var grid = document.querySelector(".stories-grid");
    if (!buttons.length || !stories.length) return;

    var known = { all: "all" };
    buttons.forEach(function (b) {
      var v = b.getAttribute("data-filter");
      known[v.toLowerCase()] = v;
    });

    function apply(cat, updateHash) {
      var shown = 0;
      stories.forEach(function (s) {
        var match = cat === "all" || s.getAttribute("data-category") === cat;
        s.classList.toggle("is-hidden", !match);
        if (match) shown++;
      });
      buttons.forEach(function (b) {
        if (!b.classList.contains("filter-btn")) return;
        var on = b.getAttribute("data-filter") === cat;
        b.classList.toggle("is-active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
      if (grid) grid.classList.toggle("is-hidden", !grid.querySelector(".story:not(.is-hidden)"));
      if (empty) empty.hidden = shown !== 0;
      if (updateHash && window.history && history.replaceState) {
        history.replaceState(null, "", cat === "all"
          ? location.pathname + location.search
          : "#" + encodeURIComponent(cat.toLowerCase()));
      }
    }

    buttons.forEach(function (b) {
      b.addEventListener("click", function () { apply(b.getAttribute("data-filter"), true); });
    });

    var hash = "";
    try { hash = decodeURIComponent((location.hash || "").replace(/^#/, "")).toLowerCase(); } catch (err) { hash = ""; }
    apply(hash && known[hash] ? known[hash] : "all", false);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
"""

ROOT_NETLIFY_TOML = """# Daily Real Story — Netlify config
[build]
  publish = "site"

[[headers]]
  for = "/*"
  [headers.values]
    X-Content-Type-Options = "nosniff"
    Referrer-Policy = "strict-origin-when-cross-origin"
"""

SITE_NETLIFY_TOML = """# Generated by build_site.py. Publish directory is configured in the root netlify.toml.
[[headers]]
  for = "/*"
  [headers.values]
    X-Content-Type-Options = "nosniff"
    Referrer-Policy = "strict-origin-when-cross-origin"
"""


# --------------------------------------------------------------------------- #
# Build
# --------------------------------------------------------------------------- #

def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def build():
    if SITE_DIR.exists():
        shutil.rmtree(SITE_DIR)
    SITE_DIR.mkdir(parents=True)
    if ASSETS_DIR.is_dir():
        shutil.copytree(ASSETS_DIR, SITE_DIR / "assets", dirs_exist_ok=True)

    editions = load_editions()

    write(SITE_DIR / "styles.css", CSS)
    write(SITE_DIR / "app.js", JS)
    write(SITE_DIR / "netlify.toml", SITE_NETLIFY_TOML)
    if not (ROOT / "netlify.toml").exists():
        write(ROOT / "netlify.toml", ROOT_NETLIFY_TOML)

    if editions:
        latest = editions[0]
        title = f"{SITE_NAME} — {short_date(latest['date'])}"
        write(SITE_DIR / "index.html", page(title, edition_body(latest, editions, "", True), "", TAGLINE))
    else:
        write(SITE_DIR / "index.html", page(SITE_NAME, empty_home(), "", TAGLINE))

    for e in editions:
        title = f"{SITE_NAME} — {short_date(e['date'])}"
        write(SITE_DIR / "editions" / f"{e['date']}.html",
              page(title, edition_body(e, editions, "../", e is editions[0]), "../", TAGLINE))

    write(SITE_DIR / "archive.html",
          page(f"Archive — {SITE_NAME}", archive_body(editions), "", f"Archive of {SITE_NAME} editions."))

    total = sum(len(e["stories"]) for e in editions)
    print(f"Built {len(editions)} edition(s), {total} stories -> {SITE_DIR}")
    for e in editions:
        print(f"  {e['date']}: {len(e['stories'])} stories")
    if warnings:
        print(f"{len(warnings)} warning(s).")
    return 0


if __name__ == "__main__":
    sys.exit(build())

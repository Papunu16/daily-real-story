#!/usr/bin/env python3
"""
Ross Report (curated by Ross Levinsohn) - static site generator.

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

SITE_NAME = "Ross Report"
SITE_SUBHEAD = "Things I find interesting every day"
SUBSTACK_URL = "https://rossreport.substack.com"
LOGO_PATH = "/assets/ross-report-logo.svg"
SITE_URL = "https://daily-real-story.netlify.app"
AUTHOR = "Ross Levinsohn"
TAGLINE = "Things I find interesting every day"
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

INTRO = ("Every morning I pull the ten stories across politics, business, markets, tech, sports, "
         "entertainment, and culture that actually caught my eye—and that you might find worth five "
         "minutes of yours. Each comes with the short version, why it matters, and a straight look at "
         "what the headlines are spinning or leaving on the cutting-room floor. No lectures, no tribal "
         "talking points—just the signal behind the noise.")

META_DESCRIPTION = f"{SITE_NAME} — {SITE_SUBHEAD}. " + INTRO


def cat_slug(cat):
    return re.sub(r"[^a-z0-9]+", "-", cat.lower()).strip("-")


def media_html(story, prefix, eager=False):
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
                f'loading="{"eager" if eager else "lazy"}" decoding="async" onerror="{IMG_ONERROR}">{cap}</figure>')
    return ""


def story_parts(story, prefix):
    """Shared pieces of a story card."""
    cat = norm_category(text(story, "category"))
    src_name = text(story, "source_name")
    src_url = safe_url(text(story, "source_url"))
    if src_url:
        source = (f'<a class="source-link" href="{esc(src_url)}" target="_blank" rel="noopener noreferrer">'
                  f'Read at {esc(src_name or "the source")} <span aria-hidden="true">&#8599;</span></a>')
        head_open = f'<a href="{esc(src_url)}" target="_blank" rel="noopener noreferrer">'
        head_close = "</a>"
    else:
        source = f'<span class="source-link source-plain">Source: {esc(src_name)}</span>' if src_name else ""
        head_open = head_close = ""
    is_slant = text(story, "angle_type").lower().replace("-", "_").replace(" ", "_") == "media_slant"
    extra_video = ""
    if text(story, "video_url"):
        kind = video_embed(text(story, "video_url"))
        if kind and kind[0] == "link":
            extra_video = (f'<p class="video-link"><a href="{esc(kind[1])}" target="_blank" '
                           'rel="noopener noreferrer">Watch video &#8594;</a></p>')
    return {
        "cat": cat,
        "slug": cat_slug(cat),
        "headline": text(story, "headline"),
        "source": source,
        "head_open": head_open,
        "head_close": head_close,
        "tldr": text(story, "tldr"),
        "analysis": text(story, "analysis"),
        "real": text(story, "real_story_angle") or text(story, "real_story"),
        "is_slant": is_slant,
        "label": "Media Slant" if is_slant else "The Real Story",
        "sub": "How the coverage is being framed" if is_slant else "What the coverage is leaving out",
        "extra_video": extra_video,
    }


def kicker_html(p, rank, lead=False):
    label = f"Lead Story · {rank:02d}" if lead else f"{rank:02d}"
    return ('<div class="story-kicker">'
            f'<span class="rank">{esc(label)}</span>'
            f'<span class="cat-pill cat-{esc(p["slug"])}">{esc(p["cat"])}</span></div>')


def tldr_html(p, ribbon=False):
    if not p["tldr"]:
        return ""
    cls = "tldr tldr-ribbon" if ribbon else "tldr"
    return f'<div class="{cls}"><span class="tldr-label">TL;DR</span><p>{esc(p["tldr"])}</p></div>'


def analysis_html(p):
    if not p["analysis"]:
        return ""
    return f'<div class="analysis"><h4 class="section-label">Analysis</h4>{paragraphs(p["analysis"])}</div>'


def real_html(p):
    if not p["real"]:
        return ""
    return (f'<aside class="real-story{" slant" if p["is_slant"] else ""}">'
            f'<div class="real-story-label"><span class="rs-title">{esc(p["label"])}</span>'
            f'<span class="real-story-sub">{esc(p["sub"])}</span></div>'
            f'<div class="real-story-text">{paragraphs(p["real"])}</div></aside>')


def story_html(story, prefix, variant="brief"):
    """variant: 'lead' (story #1), 'feature' (#2-#3), 'brief' (#4-#10)."""
    rank = story["_rank"]
    p = story_parts(story, prefix)
    media = media_html(story, prefix, eager=(variant == "lead"))
    htag = "h2" if variant == "lead" else "h3"
    cls = {"lead": "story story-lead", "feature": "story story-feature"}.get(variant, "story story-card")
    if not media:
        cls += " no-media"
    headline = (f'<{htag} class="story-headline">{p["head_open"]}{esc(p["headline"])}{p["head_close"]}</{htag}>')
    source = f'<div class="story-source">{p["source"]}</div>' if p["source"] else ""

    out = [f'<article class="{cls}" data-category="{esc(p["cat"])}" id="story-{rank}">']
    if variant == "lead":
        out.append('<div class="lead-top"><div class="lead-copy">')
        out.append(kicker_html(p, rank, lead=True))
        out.append(headline)
        if source:
            out.append(source)
        out.append("</div>")
        if media:
            out.append(f'<div class="lead-media">{media}</div>')
        out.append("</div>")
        out.append(tldr_html(p, ribbon=True))
        body = analysis_html(p) + real_html(p) + p["extra_video"]
        if body:
            out.append(f'<div class="lead-bottom">{body}</div>')
    else:
        if media:
            out.append(media)
        out.append('<div class="story-head">')
        if variant == "brief":
            out.append(f'<span class="rank-num" aria-hidden="true">{rank:02d}</span>')
            out.append('<div class="story-kicker">'
                       f'<span class="rank sr-only">Story {rank}</span>'
                       f'<span class="cat-pill cat-{esc(p["slug"])}">{esc(p["cat"])}</span></div>')
        else:
            out.append(kicker_html(p, rank))
        out.append(headline)
        if source:
            out.append(source)
        out.append("</div>")
        out.append('<div class="story-body">')
        out.append(tldr_html(p))
        out.append(analysis_html(p))
        out.append(real_html(p))
        out.append(p["extra_video"])
        out.append("</div>")
    out.append("</article>")
    return "\n".join(x for x in out if x)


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


def masthead(prefix, active, date_iso=None, issue_no=None, intro=True):
    if date_iso:
        bits = []
        if issue_no:
            bits.append(f'<span class="mast-issue">Edition No. {issue_no}</span>')
        bits.append(f'<span class="mast-date">{esc(long_date(date_iso))}</span>')
        meta = '<span class="mast-sep" aria-hidden="true">·</span>'.join(bits)
    else:
        meta = '<span class="mast-date">The Archive</span>'

    def navlink(href, lbl, key):
        cur = ' aria-current="page"' if key == active else ""
        return f'<a href="{prefix}{href}"{cur}>{lbl}</a>'

    intro_strip = (f'<div class="intro-strip"><div class="wrap">'
                   f'<p class="site-intro"><span class="intro-label">About this brief</span>{esc(INTRO)}</p>'
                   '</div></div>') if intro else ""

    return f"""<header class="masthead">
  <div class="mast-top"><div class="wrap mast-top-inner">
    <span class="mast-top-left">Politics · Business · Finance · Sports · Tech · Culture</span>
    <nav class="mast-nav" aria-label="Site">{navlink("index.html", "Today", "today")}{navlink("archive.html", "Archive", "archive")}<a class="mast-substack" href="{SUBSTACK_URL}" rel="noopener">Substack</a></nav>
  </div></div>
  <div class="wrap mast-main">
    <p class="mast-eyebrow">Ross Levinsohn <span aria-hidden="true">·</span> Daily Brief</p>
    <div class="mast-lockup">
      <a class="mast-logo-link" href="{prefix}index.html" aria-label="{esc(SITE_NAME)} home">
        <img class="mast-logo" src="{LOGO_PATH}" width="84" height="84" alt="Ross Report logo: upright R and mirrored R">
      </a>
      <div class="mast-lockup-text">
        <h1 class="mast-h1"><a class="mast-title" href="{prefix}index.html">{esc(SITE_NAME)}</a></h1>
        <p class="mast-subhead">{esc(SITE_SUBHEAD)}</p>
      </div>
    </div>
    <div class="mast-meta">{meta}</div>
  </div>
{intro_strip}
</header>"""


def footer(prefix, editions, current_date=None, column=False):
    recent = [e for e in editions if e["date"] != current_date][:5]
    links = "".join(f'<li><a href="{prefix}editions/{e["date"]}.html">{esc(short_date(e["date"]))}</a></li>'
                    for e in recent)
    recent_block = f'<ul class="foot-recent">{links}</ul>' if links else ""
    year = dt.date.today().year
    desc = "" if column else ('<p class="foot-desc">Ten stories every morning, the short version, and a straight look at '
                              'what the headlines are spinning or leaving out.</p>')
    return f"""<footer class="site-footer"><div class="wrap foot-inner">
  <div class="foot-brand">
    <p class="foot-eyebrow">Ross Levinsohn <span aria-hidden="true">·</span> Daily Brief</p>
    <a class="foot-title" href="{prefix}index.html">{esc(SITE_NAME)}</a>
    <p class="foot-subhead">{esc(SITE_SUBHEAD)}</p>
    {desc}
    <p class="foot-substack"><a href="{SUBSTACK_URL}" rel="noopener">Read Ross Report on Substack &#8594;</a></p>
  </div>
  <div class="foot-links">
    <h2>Past editions</h2>
    <ul><li><a href="{prefix}archive.html">Full archive &#8594;</a></li></ul>
    {recent_block}
  </div>
  <p class="foot-note"><span class="foot-brandline">{esc(SITE_NAME)} · {esc(SITE_SUBHEAD)}</span> © {year}. Headlines link to original reporting from the named sources. Analysis, “Media Slant,” and “The Real Story” commentary are editorial opinion.</p>
</div></footer>"""


FONTS = ("https://fonts.googleapis.com/css2?family=Newsreader:ital,opsz,wght@0,6..72,400;0,6..72,500;"
         "0,6..72,600;0,6..72,700;1,6..72,400;1,6..72,500&amp;family=Plus+Jakarta+Sans:wght@400;500;600;700;800"
         "&amp;family=IBM+Plex+Mono:wght@400;500;600&amp;display=swap")


def page(title, body, prefix, description):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title, quote=False)}</title>
<meta name="description" content="{esc(description)}">
<meta name="author" content="Ross Levinsohn">
<meta name="color-scheme" content="light">
<meta name="theme-color" content="#121720">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:site_name" content="{esc(SITE_NAME)}">
<meta property="og:type" content="website">
<meta property="og:image" content="{SITE_URL}{LOGO_PATH}">
<meta name="twitter:image" content="{SITE_URL}{LOGO_PATH}">
<meta name="twitter:card" content="summary">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(description)}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="{FONTS}" rel="stylesheet">
<link rel="stylesheet" href="{prefix}styles.css">
<link rel="icon" type="image/svg+xml" href="{LOGO_PATH}">
<script src="{prefix}app.js" defer></script>
</head>
<body>
<a class="skip-link" href="#main">Skip to stories</a>
{body}
</body>
</html>
"""


def section_head(label, note, cls=""):
    return (f'<div class="block-head {cls}"><h2 class="block-title">{esc(label)}</h2>'
            f'<span class="block-rule" aria-hidden="true"></span>'
            + (f'<span class="block-note">{esc(note)}</span>' if note else "") + "</div>")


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
        parts.append(f'<p class="edition-banner"><span>Archive edition · {esc(long_date(edition["date"]))}</span> '
                     f'<a href="{prefix}index.html">Go to today’s edition &#8594;</a></p>')
    if intro:
        parts.append(f'<p class="edition-intro">{esc(intro)}</p>')

    if not stories:
        parts.append('<p class="empty-note">No stories are listed for this edition.</p>')
    else:
        parts.append('<section class="lead-block story-block" aria-label="Lead story">')
        parts.append(story_html(stories[0], prefix, "lead"))
        parts.append("</section>")
        features = stories[1:3]
        briefs = stories[3:]
        if features:
            parts.append('<section class="feature-block story-block" aria-label="Featured stories">')
            parts.append(section_head("Also on my radar", f"No. {features[0]['_rank']:02d}"
                                      + (f" – {features[-1]['_rank']:02d}" if len(features) > 1 else "")))
            parts.append('<div class="feature-row">')
            parts.extend(story_html(s, prefix, "feature") for s in features)
            parts.append("</div></section>")
        if briefs:
            parts.append('<section class="briefing-block story-block" aria-label="The briefing">')
            parts.append(section_head("The briefing", f"No. {briefs[0]['_rank']:02d}"
                                      + (f" – {briefs[-1]['_rank']:02d}" if len(briefs) > 1 else "")))
            parts.append('<div class="briefing-grid stories-grid">')
            parts.extend(story_html(s, prefix, "brief") for s in briefs)
            parts.append("</div></section>")
        parts.append('<p class="filter-empty" hidden>Nothing in this category in this edition. '
                     '<button type="button" class="link-btn" data-filter="all">Show all stories</button></p>')

    if len(editions) > 1 or not is_home:
        nav = []
        if older:
            nav.append(f'<a class="pager-prev" href="{prefix}editions/{older["date"]}.html" rel="prev">&#8592; {esc(short_date(older["date"]))}</a>')
        else:
            nav.append("<span></span>")
        nav.append(f'<a class="pager-archive" href="{prefix}archive.html">All editions</a>')
        if newer:
            target = f"{prefix}index.html" if newer is editions[0] else f'{prefix}editions/{newer["date"]}.html'
            nav.append(f'<a class="pager-next" href="{target}" rel="next">{esc(short_date(newer["date"]))} &#8594;</a>')
        else:
            nav.append("<span></span>")
        parts.append('<nav class="pager" aria-label="Edition navigation">' + "".join(nav) + "</nav>")

    parts.append("</main>")
    parts.append(footer(prefix, editions, edition["date"]))
    return "\n".join(parts)


def is_column(edition):
    return str(edition["meta"].get("format", "")).lower() == "column"


def inline_md(value):
    """Links, **bold** and *italic* only; everything else is escaped."""
    out = html.escape(str(value), quote=False)

    def link(m):
        url = safe_url(html.unescape(m.group(2)))
        if not url:
            return m.group(1)
        return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{m.group(1)}</a>'

    out = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, out)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)
    return re.sub(r"\*([^*]+)\*", r"<em>\1</em>", out)


def column_title(edition):
    return f'{text(edition["meta"], "headline")} | {SITE_NAME}'


def column_body(edition, editions, prefix, is_home):
    meta = edition["meta"]
    idx = editions.index(edition)
    newer = editions[idx - 1] if idx > 0 else None
    older = editions[idx + 1] if idx + 1 < len(editions) else None
    parts = [masthead(prefix, "today" if is_home else "edition", edition["date"], len(editions) - idx, intro=False),
             '<main id="main" class="column">']
    if not is_home:
        parts.append(f'<p class="edition-banner"><span>Archive edition</span> '
                     f'<a href="{prefix}index.html">Go to today’s edition &#8594;</a></p>')
    parts.append('<article>')
    parts.append(f'<p class="column-kicker">The column <span aria-hidden="true">·</span> '
                 f'<time datetime="{edition["date"]}">{esc(long_date(edition["date"]))}</time></p>')
    parts.append(f'<h2 class="column-headline">{html.escape(text(meta, "headline"), quote=False)}</h2>')
    parts.append(f'<p class="column-byline">{esc(meta.get("byline") or AUTHOR)} <span aria-hidden="true">·</span> '
                 f'{esc(long_date(edition["date"]))}</p>')
    parts.extend(f'<p class="column-opening">{inline_md(p)}</p>' for p in meta.get("opening", []))
    sections = meta.get("sections", [])
    for i, sec in enumerate(sections):
        closer = i == len(sections) - 1
        cls = "column-section column-closer" if closer else "column-section"
        parts.append(f'<section class="{cls}"><h3>{esc(sec["label"])}</h3>')
        parts.extend(f"<p>{inline_md(p)}</p>" for p in sec.get("paragraphs", []))
        if closer and meta.get("signoff"):
            parts.append(f'<p class="column-signoff">{inline_md(meta["signoff"])}</p>')
        parts.append("</section>")
    if meta.get("disclosure"):
        parts.append(f'<p class="column-disclosure"><em>{html.escape(meta["disclosure"], quote=False)}</em></p>')
    parts.append("</article>")
    nav = []
    nav.append(f'<a class="pager-prev" href="{prefix}editions/{older["date"]}.html" rel="prev">&#8592; {esc(short_date(older["date"]))}</a>' if older else "<span></span>")
    nav.append(f'<a class="pager-archive" href="{prefix}archive.html">All editions</a>')
    if newer:
        target = f"{prefix}index.html" if newer is editions[0] else f'{prefix}editions/{newer["date"]}.html'
        nav.append(f'<a class="pager-next" href="{target}" rel="next">{esc(short_date(newer["date"]))} &#8594;</a>')
    else:
        nav.append("<span></span>")
    parts.append('<nav class="pager" aria-label="Edition navigation">' + "".join(nav) + "</nav>")
    parts.append("</main>")
    parts.append(footer(prefix, editions, edition["date"], column=True))
    return "\n".join(parts)


def empty_home():
    return "\n".join([
        masthead("", "today"),
        '<main id="main" class="wrap"><section class="empty-note"><h2>First edition coming soon</h2>'
        f"<p>The first {esc(SITE_NAME)} edition will be published here shortly.</p></section></main>",
        footer("", []),
    ])


def archive_body(editions):
    column = bool(editions) and is_column(editions[0])
    parts = [masthead("", "archive", intro=not column), '<main id="main" class="wrap archive-main">',
             '<div class="archive-head"><p class="archive-kicker">Every edition</p>'
             '<h2 class="archive-title">Archive</h2>',
             f'<p class="archive-sub">Every edition of {esc(SITE_NAME)}, newest first.</p></div>']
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
            issue_no = len(editions) - i
            latest = ' <span class="archive-latest">Latest</span>' if i == 0 else ""
            summary = f'{len(stories)} stories · {" · ".join(cats)}'
            if is_column(e):
                lead = html.escape(text(e["meta"], "headline"), quote=False)
                summary = "Column · " + " · ".join(s["label"] for s in e["meta"].get("sections", []))
            parts.append(
                f'<li class="archive-item"><a href="{href}">'
                f'<span class="archive-date"><span class="archive-day">{d.day:02d}</span>'
                f'<span class="archive-dow">{d:%a}</span></span>'
                f'<span class="archive-info"><span class="archive-issue">Edition No. {issue_no}{latest}</span>'
                f'<span class="archive-lead">{lead}</span>'
                f'<span class="archive-meta">{esc(summary)}</span></span>'
                '<span class="archive-arrow" aria-hidden="true">&#8594;</span></a></li>')
        parts.append("</ul></section>")
    parts.append("</main>")
    parts.append(footer("", editions, column=column))
    return "\n".join(parts)

# --------------------------------------------------------------------------- #
# Static assets
# --------------------------------------------------------------------------- #

CSS = r"""/* Ross Report — curated by Ross Levinsohn. Generated by build_site.py */
.column{max-width:744px;margin:0 auto;padding:48px 24px 56px}
.column-kicker{margin:0 0 18px;font-family:var(--mono);font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:var(--rust)}
.column-headline{margin:0 0 18px;font-family:var(--serif);font-weight:600;font-size:clamp(36px,7vw,58px);line-height:1.06;letter-spacing:-.015em;text-wrap:balance}
.column-byline{margin:0 0 36px;padding-bottom:22px;border-bottom:1px solid var(--border-strong);font-family:var(--sans);font-size:13px;font-weight:600;color:var(--muted)}
.column article p{font-family:var(--serif);font-size:20px;line-height:1.68;margin:0 0 24px}
.column article p.column-byline{font-family:var(--sans);font-size:13px;margin-bottom:36px}
.column article p.column-kicker{font-family:var(--mono);font-size:12px;margin-bottom:18px}
.column article p.column-opening{font-size:23px;color:var(--ink-2)}
.column article a{color:inherit;text-decoration:underline;text-decoration-color:var(--brass-light);text-decoration-thickness:1.5px;text-underline-offset:3px}
.column article a:hover{color:var(--rust);text-decoration-color:var(--rust)}
.column-section{margin-top:52px}
.column-section h3{margin:0 0 26px;display:flex;align-items:center;gap:16px;font-family:var(--sans);font-size:14px;font-weight:800;letter-spacing:.16em;text-transform:uppercase;color:var(--rust)}
.column-section h3::after{content:"";flex:1;height:1px;background:var(--brass-soft)}
.column-closer{background:var(--paper-2);border-top:3px solid var(--brass);border-radius:0 0 var(--radius) var(--radius);padding:30px 30px 8px}
.column article p.column-signoff{font-style:italic}
.column article p.column-disclosure{margin-top:36px;font-size:16px;line-height:1.6;color:var(--muted)}
@media (max-width:600px){
  .column{padding:32px 20px 40px}
  .column article p{font-size:18.5px}
  .column article p.column-opening{font-size:20px}
  .column-closer{padding:24px 18px 4px}
}

:root{
  --paper:#F3F0E8;
  --paper-2:#EAE6DB;
  --card:#FFFFFF;
  --border:#E2DDD2;
  --border-strong:#CFC8B8;
  --ink:#161B22;
  --ink-2:#3A414C;
  --muted:#666B73;
  --dark:#121720;
  --dark-2:#1B2230;
  --dark-3:#232B3A;
  --cream:#F7F4ED;
  --cream-dim:#C9C4B8;
  --brass:#B07D36;
  --brass-light:#C89246;
  --brass-soft:#E9D9BE;
  --rust:#A63429;
  --rust-dark:#862A21;
  --rust-tint:#FBF1EE;
  --rust-tint-2:#F6E4DF;

  --cat-politics:#2B3F63;
  --cat-business:#34503F;
  --cat-finance:#1F5558;
  --cat-sports:#8A5A22;
  --cat-entertainment:#5A3F5E;
  --cat-technology:#34597F;
  --cat-culture:#6A5A2E;
  --cat-news:#4A4F57;

  --serif:"Newsreader","Iowan Old Style","Palatino Linotype",Palatino,Georgia,"Times New Roman",serif;
  --sans:"Plus Jakarta Sans",Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;
  --mono:"IBM Plex Mono",ui-monospace,SFMono-Regular,Menlo,Consolas,"Liberation Mono",monospace;

  --wrap:1240px;
  --radius:6px;
  --shadow:0 1px 2px rgba(22,27,34,.04),0 6px 18px -10px rgba(22,27,34,.14);
  --shadow-hover:0 2px 4px rgba(22,27,34,.05),0 18px 34px -16px rgba(22,27,34,.28);
}

*,*::before,*::after{box-sizing:border-box}
html{-webkit-text-size-adjust:100%;scroll-behavior:smooth}
body{
  margin:0;background:var(--paper);color:var(--ink);
  font-family:var(--sans);font-size:16px;line-height:1.65;
  -webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;
  text-rendering:optimizeLegibility;
}
img,video,iframe{max-width:100%}
a{color:inherit}
button{font:inherit}
::selection{background:var(--brass-soft);color:var(--ink)}
:focus-visible{outline:2px solid var(--brass-light);outline-offset:3px}

.wrap{width:100%;max-width:var(--wrap);margin:0 auto;padding:0 32px}
.sr-only{position:absolute!important;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.skip-link{position:absolute;left:-9999px;top:0;background:var(--brass-light);color:var(--dark);padding:10px 16px;z-index:100;font-family:var(--mono);font-size:13px;text-transform:uppercase;letter-spacing:.08em}
.skip-link:focus{left:12px;top:12px}
.is-hidden{display:none!important}

/* ---------------------------------------------------------------- Masthead */
.masthead{background:var(--dark);color:var(--cream);position:relative}
.masthead::after{content:"";display:block;height:4px;background:linear-gradient(90deg,var(--brass-light) 0 120px,rgba(200,146,70,.35) 120px 100%)}
.mast-top{border-bottom:1px solid rgba(200,146,70,.28)}
.mast-top-inner{display:flex;align-items:center;justify-content:space-between;gap:16px;min-height:46px}
.mast-top-left{font-family:var(--mono);font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--cream-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mast-nav{display:flex;gap:4px;flex:none}
.mast-nav a{
  font-family:var(--mono);font-size:12px;font-weight:500;letter-spacing:.16em;text-transform:uppercase;
  color:var(--cream-dim);text-decoration:none;padding:6px 12px;border-radius:3px;transition:color .15s,background .15s;
}
.mast-nav a:hover{color:var(--cream)}
.mast-nav a[aria-current="page"]{color:var(--dark);background:var(--brass-light)}

.mast-main{padding:44px 32px 38px;text-align:center}
.mast-eyebrow{
  margin:0 0 14px;font-family:var(--mono);font-size:12.5px;font-weight:500;letter-spacing:.28em;text-transform:uppercase;color:var(--brass-light);
  display:flex;align-items:center;justify-content:center;gap:14px;
}
.mast-eyebrow::before,.mast-eyebrow::after{content:"";height:1px;width:56px;background:rgba(200,146,70,.55)}
.mast-eyebrow span{color:rgba(200,146,70,.7)}
.mast-lockup{display:flex;align-items:center;justify-content:center;gap:22px;text-align:left}
.mast-logo-link{flex:none;display:block;line-height:0;border-radius:14px}
.mast-logo{display:block;width:84px;height:84px;border-radius:14px}
.mast-lockup-text{min-width:0}
.mast-h1{margin:0;line-height:1}
.mast-title{
  font-family:var(--serif);font-weight:500;font-size:clamp(56px,8vw,104px);letter-spacing:-.03em;
  color:var(--cream);text-decoration:none;display:inline-block;font-optical-sizing:auto;
}
.mast-subhead{
  margin:16px 0 0;font-family:var(--serif);font-style:italic;font-weight:400;
  font-size:clamp(20px,2.3vw,28px);line-height:1.3;letter-spacing:.005em;color:var(--brass-light);
}
.mast-nav a.mast-substack{color:var(--brass-light)}
.mast-nav a.mast-substack:hover{color:var(--cream)}
.mast-meta{
  margin:22px auto 0;display:inline-flex;align-items:center;gap:14px;
  font-family:var(--mono);font-size:12px;letter-spacing:.2em;text-transform:uppercase;color:var(--cream-dim);
  padding-top:16px;border-top:1px solid rgba(200,146,70,.45);min-width:min(420px,100%);justify-content:center;
}
.mast-issue{color:var(--brass-light)}
.mast-sep{color:rgba(200,146,70,.7)}

/* Intro deck */
.intro-strip{background:var(--dark-2);border-top:1px solid rgba(247,244,237,.06)}
.intro-strip .wrap{padding-top:22px;padding-bottom:24px}
.site-intro{
  margin:0 auto;max-width:960px;padding:2px 0 2px 22px;border-left:3px solid var(--brass-light);
  font-family:var(--serif);font-size:19px;line-height:1.55;color:#E6E1D6;font-weight:400;
}
.intro-label{
  display:block;margin-bottom:6px;font-family:var(--mono);font-size:10.5px;font-weight:500;letter-spacing:.22em;text-transform:uppercase;color:var(--brass-light);
}

/* ------------------------------------------------------------- Filter bar */
.filter-bar{
  position:sticky;top:0;z-index:40;background:rgba(243,240,232,.94);
  -webkit-backdrop-filter:saturate(140%) blur(10px);backdrop-filter:saturate(140%) blur(10px);
  border-bottom:1px solid var(--border-strong);
}
.filter-inner{display:flex;gap:8px;align-items:center;padding-top:12px;padding-bottom:12px;overflow-x:auto;scrollbar-width:none}
.filter-inner::-webkit-scrollbar{display:none}
.filter-btn{
  flex:none;display:inline-flex;align-items:center;gap:8px;cursor:pointer;
  font-family:var(--mono);font-size:11.5px;font-weight:500;letter-spacing:.14em;text-transform:uppercase;
  color:var(--ink-2);background:transparent;border:1px solid var(--border-strong);border-radius:999px;
  padding:7px 13px 7px 14px;transition:background .15s,color .15s,border-color .15s;
}
.filter-btn:hover{border-color:var(--ink);color:var(--ink)}
.filter-btn.is-active{background:var(--dark);border-color:var(--dark);color:var(--cream)}
.filter-count{
  font-size:10.5px;letter-spacing:.04em;min-width:18px;text-align:center;padding:1px 5px;border-radius:999px;
  background:rgba(22,27,34,.08);color:var(--muted);
}
.filter-btn.is-active .filter-count{background:var(--brass-light);color:var(--dark)}
.filter-btn.is-empty{opacity:.45}

/* ------------------------------------------------------------------- Main */
main{padding-top:36px;padding-bottom:64px}
.edition-banner{
  display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px 20px;margin:0 0 28px;padding:12px 18px;
  background:var(--dark);color:var(--cream);border-left:4px solid var(--brass-light);border-radius:3px;
  font-family:var(--mono);font-size:12px;letter-spacing:.12em;text-transform:uppercase;
}
.edition-banner a{color:var(--brass-light);text-decoration:none}
.edition-banner a:hover{text-decoration:underline}
.edition-intro{font-family:var(--serif);font-size:20px;max-width:820px;margin:0 0 28px}

.story-block{margin:0 0 52px}
.block-head{display:flex;align-items:center;gap:18px;margin:0 0 22px}
.block-title{
  margin:0;font-family:var(--serif);font-weight:600;font-size:28px;letter-spacing:-.01em;line-height:1.1;color:var(--ink);white-space:nowrap;
}
.block-rule{flex:1;height:1px;background:var(--border-strong);position:relative}
.block-rule::before{content:"";position:absolute;left:0;top:-1px;width:64px;height:3px;background:var(--brass)}
.block-note{font-family:var(--mono);font-size:11.5px;letter-spacing:.18em;text-transform:uppercase;color:var(--brass);white-space:nowrap}

/* Shared story bits */
.story{
  background:var(--card);border:1px solid var(--border);border-radius:var(--radius);
  box-shadow:var(--shadow);overflow:hidden;position:relative;
}
.story-kicker{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin:0 0 14px}
.rank{font-family:var(--mono);font-size:12px;font-weight:600;letter-spacing:.18em;text-transform:uppercase;color:var(--brass)}
.cat-pill{
  display:inline-block;font-family:var(--mono);font-size:10.5px;font-weight:600;letter-spacing:.16em;text-transform:uppercase;
  padding:4px 9px 3px;border-radius:3px;line-height:1.3;color:#fff;background:var(--cat-news);
}
.cat-politics{background:var(--cat-politics)}
.cat-business{background:var(--cat-business)}
.cat-finance{background:var(--cat-finance)}
.cat-sports{background:var(--cat-sports)}
.cat-entertainment{background:var(--cat-entertainment)}
.cat-technology{background:var(--cat-technology)}
.cat-culture{background:var(--cat-culture)}

.story-headline{margin:0;font-family:var(--serif);font-weight:600;color:var(--ink);letter-spacing:-.012em;line-height:1.12;text-wrap:balance}
.story-headline a{text-decoration:none;color:inherit;transition:color .15s}
.story-headline a:hover{color:var(--rust)}
.story-source{margin-top:14px}
.source-link{
  font-family:var(--mono);font-size:12px;font-weight:500;letter-spacing:.06em;color:var(--ink-2);text-decoration:none;
  border-bottom:1px solid var(--brass);padding-bottom:2px;transition:color .15s;
}
.source-link:hover{color:var(--rust);border-color:var(--rust)}
.source-plain{border-bottom:0}

.story-media{margin:0;position:relative;background:var(--paper-2);overflow:hidden}
.story-media img{display:block;width:100%;height:100%;object-fit:cover;object-position:center 20%}
.story-media figcaption{
  position:absolute;right:0;bottom:0;background:rgba(18,23,32,.78);color:var(--cream);
  font-family:var(--mono);font-size:10px;letter-spacing:.06em;padding:3px 8px;
}
.story-video{aspect-ratio:16/9}
.story-video iframe,.story-video video{display:block;width:100%;height:100%;border:0}

.tldr{background:var(--paper);border-left:3px solid var(--brass);padding:12px 16px;border-radius:0 4px 4px 0}
.tldr p{margin:0;font-size:15px;line-height:1.6;color:var(--ink)}
.tldr-label{
  display:block;font-family:var(--mono);font-size:10.5px;font-weight:600;letter-spacing:.2em;text-transform:uppercase;color:var(--brass);margin-bottom:4px;
}
.section-label{
  margin:0 0 8px;font-family:var(--mono);font-size:11px;font-weight:600;letter-spacing:.2em;text-transform:uppercase;color:var(--ink);
  display:flex;align-items:center;gap:10px;
}
.section-label::after{content:"";flex:1;height:1px;background:var(--border)}
.analysis p{margin:0 0 10px;font-size:15.5px;line-height:1.68;color:var(--ink-2)}
.analysis p:last-child{margin-bottom:0}

.real-story{
  background:var(--rust-tint);border:1px solid var(--rust-tint-2);border-left:5px solid var(--rust);
  border-radius:0 4px 4px 0;padding:16px 18px 16px 18px;
}
.real-story-label{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px;margin-bottom:8px}
.rs-title{font-family:var(--mono);font-size:12px;font-weight:600;letter-spacing:.2em;text-transform:uppercase;color:var(--rust)}
.real-story-sub{font-family:var(--serif);font-style:italic;font-size:14.5px;color:#7A4A43}
.real-story-text p{margin:0 0 10px;font-size:15px;line-height:1.66;color:#2A2320}
.real-story-text p:last-child{margin-bottom:0}
.video-link{margin:12px 0 0;font-family:var(--mono);font-size:12px;letter-spacing:.08em;text-transform:uppercase}
.video-link a{color:var(--rust)}

/* ------------------------------------------------------------- Lead story */
.story-lead{border-top:6px solid var(--dark);box-shadow:0 2px 4px rgba(22,27,34,.05),0 24px 48px -24px rgba(22,27,34,.3)}
.lead-top{display:grid;grid-template-columns:minmax(0,1.08fr) minmax(0,1fr);align-items:stretch}
.lead-copy{padding:40px 44px 40px 44px;display:flex;flex-direction:column;justify-content:center}
.story-lead .story-headline{font-size:clamp(32px,3.6vw,48px);line-height:1.06;letter-spacing:-.02em}
.story-lead .rank{color:var(--rust)}
.lead-media{position:relative;min-height:100%;background:var(--paper-2)}
.lead-media .story-media{position:absolute;inset:0;height:100%}
.lead-media .story-media.story-video{position:relative;aspect-ratio:16/10}
.story-lead.no-media .lead-top{grid-template-columns:1fr}
.story-lead.no-media .lead-copy{padding-right:44px}

.tldr-ribbon{
  background:var(--dark);border-left:0;border-radius:0;border-top:1px solid rgba(200,146,70,.35);
  padding:20px 44px 22px;display:grid;grid-template-columns:auto 1fr;gap:22px;align-items:start;
}
.tldr-ribbon .tldr-label{
  margin:3px 0 0;color:var(--dark);background:var(--brass-light);padding:4px 9px 3px;border-radius:3px;letter-spacing:.18em;
}
.tldr-ribbon p{color:var(--cream);font-family:var(--serif);font-size:20px;line-height:1.5}

.lead-bottom{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:36px;padding:32px 44px 38px;align-items:start}
.lead-bottom .analysis p{font-size:16px}
.lead-bottom .real-story{padding:20px 22px}
.lead-bottom .real-story-text p{font-size:15.5px}
.lead-bottom .video-link{grid-column:1/-1}

/* --------------------------------------------------------- Feature row */
.feature-row{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,440px),1fr));gap:28px}
.story-feature{display:flex;flex-direction:column;transition:transform .2s,box-shadow .2s}
.story-feature:hover{transform:translateY(-3px);box-shadow:var(--shadow-hover)}
.story-feature .story-media{aspect-ratio:16/9;border-bottom:1px solid var(--border)}
.story-feature .story-head{padding:28px 32px 0}
.story-feature .story-headline{font-size:clamp(26px,2.3vw,32px);line-height:1.1}
.story-feature .story-body{padding:20px 32px 32px;display:flex;flex-direction:column;gap:20px;flex:1}
.story-feature .tldr p{font-size:15.5px}

/* -------------------------------------------------------- Briefing grid */
.briefing-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:26px}
.story-card{display:flex;flex-direction:column;transition:transform .2s,box-shadow .2s}
.story-card:hover{transform:translateY(-3px);box-shadow:var(--shadow-hover)}
.story-card .story-media{aspect-ratio:16/9;border-bottom:1px solid var(--border)}
.story-card .story-head{position:relative;padding:24px 28px 0}
.story-card .rank-num{
  position:absolute;right:24px;top:14px;font-family:var(--serif);font-weight:500;font-size:58px;line-height:1;
  color:transparent;-webkit-text-stroke:1.2px rgba(176,125,54,.55);letter-spacing:-.03em;pointer-events:none;
}
.story-card .story-kicker{padding-right:84px}
.story-card .story-headline{font-size:25px;line-height:1.14;padding-right:0}
.story-card .story-body{padding:18px 28px 28px;display:flex;flex-direction:column;gap:18px;flex:1}
.story-card .real-story{margin-top:auto}

/* --------------------------------------------------------------- Pager */
.pager{
  display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:16px;margin-top:8px;padding:22px 0 0;border-top:1px solid var(--border-strong);
  font-family:var(--mono);font-size:12px;letter-spacing:.12em;text-transform:uppercase;
}
.pager a{text-decoration:none;color:var(--ink-2)}
.pager a:hover{color:var(--rust)}
.pager-next{text-align:right}
.pager-archive{color:var(--brass)!important;border:1px solid var(--brass);border-radius:999px;padding:7px 16px}

.filter-empty,.empty-note{
  text-align:center;padding:48px 20px;font-family:var(--serif);font-size:22px;color:var(--ink-2);
  border:1px dashed var(--border-strong);border-radius:var(--radius);background:rgba(255,255,255,.5);
}
.link-btn{background:none;border:0;color:var(--rust);cursor:pointer;text-decoration:underline;font-family:var(--sans);font-size:16px;padding:0}

/* -------------------------------------------------------------- Archive */
.archive-main{padding-top:44px}
.archive-head{margin:0 0 36px;padding-bottom:22px;border-bottom:1px solid var(--border-strong);position:relative}
.archive-head::after{content:"";position:absolute;left:0;bottom:-2px;width:88px;height:3px;background:var(--brass)}
.archive-kicker{margin:0 0 8px;font-family:var(--mono);font-size:11.5px;letter-spacing:.22em;text-transform:uppercase;color:var(--brass)}
.archive-title{margin:0;font-family:var(--serif);font-weight:500;font-size:clamp(42px,5.5vw,64px);letter-spacing:-.02em;line-height:1}
.archive-sub{margin:12px 0 0;font-family:var(--serif);font-style:italic;font-size:19px;color:var(--ink-2)}
.archive-month{margin:0 0 36px}
.archive-month h3{margin:0 0 14px;font-family:var(--mono);font-size:12px;font-weight:600;letter-spacing:.2em;text-transform:uppercase;color:var(--muted)}
.archive-list{list-style:none;margin:0;padding:0;display:grid;gap:14px}
.archive-item a{
  display:grid;grid-template-columns:92px 1fr auto;align-items:center;gap:24px;
  background:var(--card);border:1px solid var(--border);border-left:4px solid var(--dark);border-radius:var(--radius);
  padding:20px 26px 20px 22px;text-decoration:none;box-shadow:var(--shadow);transition:transform .2s,box-shadow .2s,border-color .2s;
}
.archive-item a:hover{transform:translateY(-2px);box-shadow:var(--shadow-hover);border-left-color:var(--brass)}
.archive-date{display:flex;flex-direction:column;align-items:center;border-right:1px solid var(--border);padding-right:22px}
.archive-day{font-family:var(--serif);font-size:40px;line-height:1;color:var(--ink);font-weight:500}
.archive-dow{font-family:var(--mono);font-size:11px;letter-spacing:.2em;text-transform:uppercase;color:var(--brass);margin-top:6px}
.archive-info{display:flex;flex-direction:column;gap:5px;min-width:0}
.archive-issue{font-family:var(--mono);font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:var(--brass)}
.archive-lead{font-family:var(--serif);font-size:23px;line-height:1.2;font-weight:600;color:var(--ink)}
.archive-meta{font-family:var(--mono);font-size:11.5px;letter-spacing:.06em;color:var(--muted)}
.archive-latest{display:inline-block;margin-left:8px;background:var(--rust);color:#fff;padding:2px 7px 1px;border-radius:3px;letter-spacing:.16em;font-size:10px}
.archive-arrow{font-size:24px;color:var(--brass)}

/* --------------------------------------------------------------- Footer */
.site-footer{background:var(--dark);color:var(--cream-dim);border-top:4px solid var(--brass-light);margin-top:24px}
.foot-inner{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:28px 48px;padding-top:48px;padding-bottom:40px}
.foot-eyebrow{margin:0 0 8px;font-family:var(--mono);font-size:11px;letter-spacing:.24em;text-transform:uppercase;color:var(--brass-light)}
.foot-title{display:inline-block;font-family:var(--serif);font-weight:500;font-size:38px;letter-spacing:-.02em;color:var(--cream);text-decoration:none;line-height:1.05}
.foot-subhead{margin:8px 0 0;font-family:var(--serif);font-style:italic;font-size:18px;line-height:1.35;color:var(--brass-light)}
.foot-desc{margin:12px 0 0;max-width:520px;font-size:15px;line-height:1.6}
.foot-substack{margin:14px 0 0}
.foot-substack a{font-family:var(--mono);font-size:12px;letter-spacing:.08em;color:var(--cream);text-decoration:none;border-bottom:1px solid rgba(200,146,70,.5);padding-bottom:1px}
.foot-substack a:hover{color:var(--brass-light)}
.foot-links h2{margin:0 0 12px;font-family:var(--mono);font-size:11px;font-weight:600;letter-spacing:.22em;text-transform:uppercase;color:var(--brass-light)}
.foot-links ul{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:8px 18px}
.foot-recent{margin-top:10px!important}
.foot-links a{font-family:var(--mono);font-size:12.5px;letter-spacing:.06em;color:var(--cream);text-decoration:none;border-bottom:1px solid rgba(200,146,70,.5);padding-bottom:1px}
.foot-links a:hover{color:var(--brass-light)}
.foot-note{grid-column:1/-1;margin:8px 0 0;padding-top:22px;border-top:1px solid rgba(247,244,237,.1);font-size:12.5px;line-height:1.6;color:#9A958A}
.foot-brandline{display:block;font-family:var(--mono);font-size:11.5px;letter-spacing:.16em;text-transform:uppercase;color:var(--cream);margin-bottom:6px}

/* ----------------------------------------------------------- Responsive */
@media (max-width:1024px){
  .lead-copy{padding:32px 32px 34px}
  .lead-bottom{padding:28px 32px 32px;gap:28px}
  .tldr-ribbon{padding:18px 32px 20px}
  .story-card .story-headline{font-size:23px}
}
@media (max-width:900px){
  .lead-top{grid-template-columns:1fr}
  .lead-media{aspect-ratio:16/9}
  .lead-media .story-media{position:absolute}
  .lead-bottom{grid-template-columns:1fr;gap:24px}
  .briefing-grid{grid-template-columns:1fr}
  .feature-row{grid-template-columns:1fr}
}
@media (max-width:680px){
  body{font-size:15.5px}
  .wrap{padding-left:18px;padding-right:18px}
  .mast-top-inner{min-height:44px}
  .mast-top-left{display:none}
  .mast-top-inner{justify-content:flex-end}
  .mast-nav a{padding:6px 10px}
  .mast-main{padding:30px 18px 26px}
  .mast-eyebrow{font-size:11px;letter-spacing:.22em;gap:10px;margin-bottom:12px}
  .mast-eyebrow::before,.mast-eyebrow::after{width:24px}
  .mast-lockup{gap:14px}
  .mast-logo{width:58px;height:58px;border-radius:11px}
  .mast-logo-link{border-radius:11px}
  .mast-title{font-size:clamp(40px,11.5vw,60px)}
  .mast-subhead{font-size:17px;margin-top:8px}
  .mast-meta{margin-top:18px;padding-top:13px;font-size:10.5px;letter-spacing:.14em;gap:10px;min-width:0}
  .intro-strip .wrap{padding-top:18px;padding-bottom:20px}
  .site-intro{font-size:16.5px;line-height:1.55;padding-left:16px}
  .filter-inner{padding-left:18px;padding-right:18px;gap:6px}
  .filter-btn{font-size:11px;padding:6px 11px 6px 12px}
  main{padding-top:24px;padding-bottom:44px}
  .story-block{margin-bottom:40px}
  .block-head{gap:12px;margin-bottom:16px}
  .block-title{font-size:24px}
  .block-note{font-size:10.5px;letter-spacing:.14em}
  .story-lead .story-headline{font-size:30px}
  .lead-copy{padding:24px 20px 26px}
  .tldr-ribbon{grid-template-columns:1fr;gap:10px;padding:18px 20px 20px}
  .tldr-ribbon .tldr-label{justify-self:start}
  .tldr-ribbon p{font-size:17.5px}
  .lead-bottom{padding:22px 20px 24px}
  .story-feature .story-head{padding:22px 20px 0}
  .story-feature .story-body{padding:16px 20px 24px}
  .story-feature .story-headline{font-size:26px}
  .story-card .story-head{padding:22px 20px 0}
  .story-card .story-body{padding:16px 20px 22px}
  .story-card .rank-num{font-size:46px;right:18px;top:14px}
  .story-card .story-headline{font-size:23px}
  .real-story{padding:14px 14px 14px 15px}
  .pager{gap:10px;font-size:11px;letter-spacing:.08em}
  .pager-archive{padding:6px 12px}
  .archive-item a{grid-template-columns:64px 1fr;gap:16px;padding:16px 16px 16px 14px}
  .archive-date{padding-right:14px}
  .archive-day{font-size:32px}
  .archive-lead{font-size:19px}
  .archive-arrow{display:none}
  .foot-inner{grid-template-columns:1fr;padding-top:36px;padding-bottom:32px}
  .foot-title{font-size:32px}
}
@media (prefers-reduced-motion:reduce){
  html{scroll-behavior:auto}
  *{transition:none!important}
}
@media print{
  .filter-bar,.mast-nav,.pager{display:none}
  .story{box-shadow:none;break-inside:avoid}
}
"""

JS = r"""/* Ross Report — category filter + image fallback. Generated by build_site.py */
(function () {
  "use strict";

  // If an image fails to load, remove its figure so no broken-image icon shows.
  function dropImage(img) {
    var fig = img.closest(".story-media");
    var story = img.closest(".story");
    if (fig) fig.remove();
    if (story) {
      var holder = story.querySelector(".lead-media");
      if (holder && !holder.querySelector(".story-media")) holder.remove();
      if (!story.querySelector(".story-media")) story.classList.add("no-media");
    }
  }

  document.addEventListener("error", function (e) {
    var t = e.target;
    if (t && t.tagName === "IMG") dropImage(t);
  }, true);

  function init() {
    Array.prototype.forEach.call(document.querySelectorAll(".story-media img"), function (img) {
      if (img.complete && img.naturalWidth === 0) dropImage(img);
    });

    var buttons = Array.prototype.slice.call(document.querySelectorAll("[data-filter]"));
    var stories = Array.prototype.slice.call(document.querySelectorAll(".story[data-category]"));
    var blocks = Array.prototype.slice.call(document.querySelectorAll(".story-block"));
    var empty = document.querySelector(".filter-empty");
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
      // Hide a section (lead / features / briefing) and its heading when none of its stories match.
      blocks.forEach(function (blk) {
        blk.classList.toggle("is-hidden", !blk.querySelector(".story:not(.is-hidden)"));
      });
      buttons.forEach(function (b) {
        if (!b.classList.contains("filter-btn")) return;
        var on = b.getAttribute("data-filter") === cat;
        b.classList.toggle("is-active", on);
        b.setAttribute("aria-pressed", on ? "true" : "false");
      });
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

ROOT_NETLIFY_TOML = """# Ross Report (Ross Levinsohn) — Netlify config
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


def edition_title(date_iso):
    return f"{SITE_NAME} — {short_date(date_iso)} | {SITE_SUBHEAD}"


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

    def render(e, prefix, is_home):
        if is_column(e):
            return page(column_title(e), column_body(e, editions, prefix, is_home), prefix,
                        text(e["meta"], "dek") or SITE_SUBHEAD)
        title = f"{SITE_NAME} — {SITE_SUBHEAD}" if prefix == "" else edition_title(e["date"])
        return page(title, edition_body(e, editions, prefix, is_home), prefix, META_DESCRIPTION)

    if editions:
        write(SITE_DIR / "index.html", render(editions[0], "", True))
    else:
        write(SITE_DIR / "index.html", page(f"{SITE_NAME} — {SITE_SUBHEAD}", empty_home(), "", META_DESCRIPTION))

    for e in editions:
        write(SITE_DIR / "editions" / f"{e['date']}.html", render(e, "../", e is editions[0]))

    write(SITE_DIR / "archive.html",
          page(f"Archive — {SITE_NAME} | {SITE_SUBHEAD}", archive_body(editions), "", f"Archive of {SITE_NAME} editions, curated by {AUTHOR}. {SITE_SUBHEAD}."))

    total = sum(len(e["stories"]) for e in editions)
    print(f"Built {len(editions)} edition(s), {total} stories -> {SITE_DIR}")
    for e in editions:
        print(f"  {e['date']}: " + ("column" if is_column(e) else f"{len(e['stories'])} stories"))
    if warnings:
        print(f"{len(warnings)} warning(s).")
    return 0


if __name__ == "__main__":
    sys.exit(build())

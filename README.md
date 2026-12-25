# Ross Report — Ross Levinsohn

**Ross Report** — *Things I find interesting every day* — is Ross Levinsohn's daily brief: the ten stories across Politics, Business, Finance, Entertainment, Sports, Technology, and Culture that caught his eye, picked for readers who want the signal behind the noise (men ages 35-75).

Each story includes:

- a link to the original source
- a TL;DR (the short version)
- a short analysis paragraph (why it matters)
- a direct **Media Slant** or **The Real Story** section on what the coverage leaves out and how left- and right-leaning media frame it

The Substack edition lives at https://rossreport.substack.com, linked quietly from the site navigation and footer.

The homepage shows the latest edition. Every past edition has its own page under `site/editions/`, and `site/archive.html` lists them all.

## Design

- Dark charcoal-navy masthead with the "Ross Levinsohn · Daily Brief" eyebrow, the "Ross Report" title, the subhead "Things I find interesting every day," edition metadata, and the personal intro.
- Typography: Newsreader (headlines), Plus Jakarta Sans (body), IBM Plex Mono (metadata, ranks, category pills).
- Magazine rhythm: a full-width lead story (#1), a two-up feature row (#2–#3), and a two-column briefing grid (#4–#10), collapsing to one column on mobile.
- Sticky category filter with live counts.

## Layout

```
build_site.py              Static site generator (Python 3 standard library only)
netlify.toml               Netlify config: publish directory is "site"
editions/YYYY-MM-DD.json   Source content, one file per daily edition
assets/                    Optional local images/media, copied into site/assets/
site/                      Generated static site (what Netlify publishes)
  index.html               Latest edition
  archive.html             Archive of all editions
  editions/YYYY-MM-DD.html One page per edition
  styles.css, app.js       Styling and category filtering
```

## Build

Regenerate `site/` from the edition JSON files:

```bash
python3 build_site.py
```

To publish a new day, add `editions/YYYY-MM-DD.json`, run `python3 build_site.py`, and commit the new JSON plus the regenerated `site/` files.

## Hosting

The site is hosted on Netlify (project `daily-real-story`, https://daily-real-story.netlify.app). The root `netlify.toml` sets `publish = "site"`, so a Netlify build connected to this repository serves the generated `site/` folder from the `main` branch.

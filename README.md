# Daily Real Story

**Daily Real Story** is a daily news digest of the 10 most relevant stories across Politics, Business, Finance, Entertainment, Sports, Technology, and Culture, written for men ages 35-75.

Each story includes:

- a link to the original source
- a short analysis paragraph (2-4 sentences)
- a TL;DR
- a direct **Real Story** section on what the coverage leaves out and how left- and right-leaning media frame it

The homepage shows the latest edition. Every past edition has its own page under `site/editions/`, and `site/archive.html` lists them all.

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

The site is hosted on Netlify. The root `netlify.toml` sets `publish = "site"`, so a Netlify build connected to this repository serves the generated `site/` folder from the `main` branch.

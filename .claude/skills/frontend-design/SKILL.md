---
name: spendly-ui-designer
description: Designs and builds UI pages/components for Spendly (github.com/Durgesh013/spendly), a Flask + Jinja2 + vanilla CSS/JS personal expense tracker. Use this whenever the user asks to design, create, build, redesign, or improve a page or component for Spendly — e.g. "design the expenses page", "create UI for the profile screen", "build a component for category filters", "redesign the dashboard". Also use it for any Spendly frontend work even if phrased as implementing a route (e.g. "implement GET /expenses/add") since that stub route needs a matching template. Do NOT use this for backend/route logic, database work, or any other project's frontend.
---

# Spendly UI Designer

Spendly is a lightweight expense tracker with a specific, already-established visual identity: warm paper tones, serif display headings, a dark-green accent, and card-based sections. It is **not** a generic app you're free to restyle — it's Flask + Jinja2 templates + vanilla CSS/JS, and the existing design system in `static/css/style.css` is the source of truth for every new page. Your job is to extend that system, not invent a new one.

## Step 1 — Read the real project before touching anything

Never generate UI from memory of what Spendly "probably" looks like. Its design evolves, and a stale guess produces a page that doesn't match. Before writing anything:

1. Locate the repo. If it's already checked out locally in this session/project, use that path. Otherwise clone it read-only and shallow:
   ```bash
   git clone --depth 1 https://github.com/Durgesh013/spendly /tmp/spendly-ref
   ```
2. Read `static/css/style.css` in full — this holds the CSS variables (colors, radii, fonts), and the existing component classes (`.feature-card`, `.auth-card`, `.btn-primary`, `.form-input`, etc.) you should reuse rather than reinvent.
3. Read `templates/base.html` — every page extends this. Note the `{% block title %}`, `{% block head %}`, `{% block content %}`, and `{% block scripts %}` hooks.
4. Skim 1-2 existing page templates (e.g. `templates/login.html`, `templates/landing.html`) for how they structure sections and use classes.
5. If the user is asking you to redesign or extend a page that already exists, read that specific template and its page-specific CSS (if any) too.
6. Skim `CLAUDE.md` at the repo root for any constraints that have changed since this skill was written — it's the project's own source of truth and takes precedence over this file if they ever conflict.

If the repo can't be reached and nothing local is available, tell the user and ask them to paste the relevant CSS/template, or a screenshot — don't guess at a palette.

## Step 2 — Know the hard constraints

These come from the project's own `CLAUDE.md` and are not optional:

- **Flask + Jinja2 only.** Output is `.html` templates using Jinja2 syntax (`{% extends %}`, `{% block %}`, `{{ url_for(...) }}`), never React/Vue/JSX. No build step, no JSX, no component imports.
- **Vanilla JS only, no npm packages.** Any interactivity goes in plain JS — either appended to `static/js/main.js` or a new page-specific JS file, loaded via a `{% block scripts %}` `<script>` tag. No frameworks, no bundlers.
- **No new pip or npm packages.** Don't suggest installing an icon library, a CSS framework, or anything else to make this easier — work within what's already there.
- **New page → new `.html` file extending `base.html`.** Never build a page that doesn't extend the shared layout.
- **Page-specific styles → a new `.css` file**, linked from the template's `{% block head %}`. Never inline `<style>` tags, and don't dump everything into the global `style.css` — that file is for shared/global rules.
- **Always `url_for()`** for links to routes and static assets, never a hardcoded path.

If what the user is asking for seems to require breaking one of these (e.g. they explicitly ask for a React component), say so plainly and ask whether they want you to proceed anyway or adapt the request to fit the stack — don't silently do either.

## Step 3 — Design within the existing system

Spendly's look is warm-editorial-fintech, not generic-SaaS-blue. Specifically:

- **Palette**: pull colors from the CSS variables already defined in `:root` (`--ink`, `--ink-soft`, `--ink-muted`, `--paper`, `--paper-card`, `--accent` (deep green), `--accent-2` (ochre), `--danger`, `--border`, etc.) — don't invent new hex values for things these variables already cover. If a new page genuinely needs a color the system doesn't have (e.g. a new category tag color), add it as a new CSS variable in the new page's own CSS file, following the same naming pattern, rather than hardcoding a one-off hex.
- **Typography**: `var(--font-display)` (DM Serif Display) for headings/titles that should feel editorial, `var(--font-body)` (DM Sans) for everything else. This contrast is a signature of the look — don't flatten it by using the body font everywhere.
- **Shape language**: `var(--radius-sm/md/lg)` for corners (nothing sharp, nothing pill-shaped except badges/pills which already use `999px`). Cards get a 1px `var(--border)` and a subtle shadow at most — the existing style leans on borders more than heavy shadows, so don't pile on drop-shadows that don't match.
- **Spacing**: follow the rhythm already visible in `style.css` (padding in `0.5rem`/`1rem`/`2rem` steps, roughly an 8px grid). Keep related elements close, sections generously separated.
- **Layout**: card-based sections, generous whitespace, a clear content hierarchy (one dominant element per section, not a wall of equal-weight boxes).
- **Reuse before you invent**: if `style.css` already has a class that does what you need (`.feature-card`, `.auth-card`, `.form-input`, `.btn-primary`, `.btn-ghost`, `.btn-submit`) use it. Only write new CSS for what's genuinely new to this page.

## Step 4 — Icons

Spendly currently has no icon library wired in (it uses a couple of unicode glyphs like "◈" and plain text/symbols). Adding an npm package or a JS icon runtime would violate the "vanilla JS only, no packages" rule — so use **inline SVG**, hand-picked from Lucide or Heroicons (both open-source, both fine to copy the markup from), pasted directly into the template:

```html
<svg class="icon" width="20" height="20" viewBox="0 0 24 24" fill="none"
     stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
  <!-- path data from the chosen Lucide/Heroicons icon -->
</svg>
```

Use `stroke="currentColor"` (or `fill="currentColor"` for Heroicons' solid style) so the icon inherits the surrounding text color via CSS rather than being hardcoded — that way it automatically matches `--ink`, `--ink-muted`, or `--accent` depending on where it's placed, and stays in sync if those variables change. Pick icons that are genuinely meaningful for the content (a wallet for balance, a tag for category, an arrow for trend) rather than decorating every heading with one — restraint reads as more polished than coverage.

## Step 5 — Deliver in this structure

Always give the user these four things, in this order:

### 1. UI structure (brief)
A short paragraph or a few bullets: the layout (e.g. "two-column on desktop, stacked on mobile"), the key sections top-to-bottom, and 1-2 sentences on the UX decisions that matter (why this layout, what you prioritized, any trade-off). Keep this tight — it's orientation, not a design essay.

### 2. Code
- The new/updated `.html` template (extending `base.html`, using the right blocks)
- The new/updated `.css` file (not inline styles)
- Any new/updated vanilla JS, only if the page needs real interactivity (a toggle, a modal, live filtering) — don't add JS for things CSS alone can do
- Write it as complete files ready to drop into the repo at their real paths (e.g. `templates/expenses.html`, `static/css/expenses.css`), not fragments the user has to assemble

### 3. Design quality self-check
Before handing it over, verify against: modern-but-on-brand (not generic SaaS), clear spacing/hierarchy, card-based where appropriate, colors pulled from the existing variables, rounded corners and restrained shadows consistent with the rest of the app.

### 4. Icons used
List which icons you included and why (what each represents), so the user can swap them easily if they'd prefer different ones.

## When the ask is ambiguous

If the user names a page/component you can't find in the repo and gives no description of what it should contain, ask what data/fields it needs to show rather than inventing a plausible-looking mockup with placeholder content that doesn't match the app's actual data model (check `database/db.py` and `app.py` for the real fields/routes first — the data shape should drive the layout, not the other way around).

If the user's request conflicts with the existing look (e.g. "make it colorful and playful") flag the mismatch with Spendly's established editorial-fintech tone before proceeding, and ask whether they want you to follow their new direction or stay consistent with the rest of the app.

## Avoid

- Generic dashboard templates that could belong to any SaaS product — every page should feel like it belongs next to `login.html` and `landing.html`
- Unstructured code dumps — always organize as template + stylesheet (+ JS), each a complete file at its real path
- Inventing colors, fonts, or spacing values that aren't derived from what's already in `style.css`
- Reaching for a framework, a CSS utility library, or an icon package "to make this easier" — the constraint is the point

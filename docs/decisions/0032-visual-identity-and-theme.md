# 0032 - Visual identity, light and dark theme

- **Status:** Accepted
- **Date:** 2026-12-21
- **Decided by:** user (Mohamed's brand kit in `docs/PowerERP-BrandKit/` and the approved redesign mockup)

## Context
The client sent a brand kit for Power ERP (logo, icons, palette) and asked for a more modern and professional
interface, still simple because it is an ERP, with a dark mode, working on desktop, tablet and phone. The screens
used a generic navy palette, a "P" drawn in CSS as the logo and emojis as menu icons.

## Decision
The look comes from CSS variables in `static/styles.css`, one set for the light theme (`:root`) and one for the
dark theme (`html[data-theme="dark"]`). A rule never writes a color itself: it uses a variable, so both themes
follow. The brand files used by the app live in `static/brand/`, copied from the kit.

Palette (brand: blue `#1DA0CE`, yellow `#FFE900`, ink `#090B0E`):

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#F3F5F7` | `#0A0D11` | page background |
| `--surface` | `#FFFFFF` | `#11161C` | cards, top bar, inputs |
| `--surface-2` | `#F7F9FA` | `#161C23` | table headers, search boxes |
| `--border` | `#E2E7EB` | `#232B34` | lines |
| `--text` | `#0E141A` | `#E8EDF1` | text |
| `--muted` | `#5A6672` | `#94A1AE` | secondary text |
| `--primary` | `#0A7AA3` | `#1DA0CE` | primary buttons, active tab |
| `--on-primary` | `#FFFFFF` | `#090B0E` | text on a primary button |
| `--primary-soft` | `#E4F4FA` | `#0E2B37` | icon tiles, selected rows |
| `--link` | `#0A7AA3` | `#4CC0E6` | links |
| `--nav-bg` | `#0B0F14` | `#06080B` | sidebar (dark in both themes) |
| `--accent` | `#FFE900` | `#FFE900` | small marks only: active menu dot, selected tab line in dark theme (`--primary` in light: yellow on white is too faint), counters, notification dot |

Status colors (background / text), light then dark: success `#E5F6EC`/`#176B3A`, `#10301F`/`#6FD69A`;
warning `#FFF4CC`/`#6E4B00`, `#352C07`/`#F5D565`; info `#E4F4FA`/`#08607F`, `#0E2B37`/`#6CCDEE`;
danger `#FDECEA`/`#A8281B`, `#3A1412`/`#F2948A`.

Rules:
- The brand blue `#1DA0CE` with white text is about 3:1, below WCAG AA, so light-theme buttons use `#0A7AA3`.
  Yellow is never a text color on a light background and never a large surface.
- Font: Inter, served from `static/brand/fonts/` (no CDN: Law 25, and the app must work offline), with the
  system stack as fallback. Radius 10 px on controls, 14 px on cards.
- Icons: line SVG icons (24 px grid, stroke `currentColor`, 1.8) from one module, `static/js/icons.js`; no emoji
  as an icon.
- Theme choice: system preference by default; the sun/moon button stores `light` or `dark` in `localStorage`
  (`powererp.theme`). A small inline script in `<head>` sets `data-theme` before the page paints, so there is no flash.
- The sidebar collapses to icons only (72 px) on desktop, remembered in `localStorage` (`powererp.nav`); on a phone
  it is a drawer over the page.
- Logo: `brand/logo-on-dark.svg` (white text) in the sidebar and on the dark half of the login screen;
  `brand/icon.svg` when collapsed and on a phone. Printed documents (invoices) keep the company logo, not this one.

Implementation details fixed with PR 1:
- `static/js/icons.js` and `static/js/theme.js` import nothing. `icon(name, size)` returns the svg string;
  `<span data-icon="name">` placeholders in `index.html` are filled by `paintIcons()`.
- Translated `aria-label`/`title` on icon-only buttons use `data-i18n-aria="key"`.
- Help sits in the sidebar footer (`foot: true` on its `MENU` entry).
- On a phone, EN/FR and the theme switch are in the drawer; the top bar keeps company, theme, avatar and sign out.
- The font is the full Inter variable file (about 350 KB, cached); subsetting it to latin is a later optimisation.
- Features shown in the mockup but not built (global search, notifications, "keep me signed in") stay out until
  they exist.

Implementation details fixed with PR 2 (components):
- No emoji or symbol glyph as an icon inside the screens either: `tests/js/icons.test.mjs` fails on ⚙ ⚠ ✕ ✓ ★ ▸ ▲
  ⓘ ＋ ⌕ ↺ ⬇ or an emoji in `static/js`. Allowed: the ⚠ inside an `<option>` text (`lookups.js`, an option cannot
  hold an svg) and typographic signs inside text (`A → B`, the minus sign `−`, `›` in breadcrumbs). An icon that
  carries meaning (a step kind, a done step, a form tab with errors) has a translated label for screen readers.
- Generic forms put Delete (left), Cancel and Save (right) in a sticky `.form-bar` at the bottom; the record's own
  actions (Post, Print...) stay in the page head. A read-only record has no bar and keeps "Back to list" in the head.
- `yesNo`: "No" is neutral (`badge off`); `.badge.no` stays the danger color for shortages and deviations.
- Every `.badge` is a pill with a leading `currentColor` dot, hidden when the badge starts with an icon.
- The CSS of document lines is written `table.grid.lines ...` so it wins over `table.grid`; PO, reception and
  supplier-invoice lines use `w-prod` / `w-desc` like the sales invoice (0031).
- A detail-grid column whose `fmt` returns HTML sets `html: true`; a resource action can set `icon`.
- Hidden screen-reader text uses the `.sr-only` class. The page padding and the sticky bar share `--page-x`,
  `--page-bottom` and `--form-bar-h`; toasts sit above the bar on a form.
- Dashboard KPIs: 3 per row by default, 6 from 1700 px, 2 at 1100 px and below, 1 under 360 px.

## Rejected alternatives
- Light sidebar: the brand board shows the logo on ink; a dark sidebar keeps the identity in both themes.
- Brand blue `#1DA0CE` for buttons in the light theme: fails contrast with white text.
- Google Fonts CDN: an outside request on every page, and the app is to be hosted in Canada for Law 25.
- An icon font or a library: one small module of SVG paths is enough and needs no build step.

## Consequences
- New CSS uses the variables; a hard-coded color in a rule is a review finding.
- A new screen is checked in both themes and at phone width.
- `MENU` entries in `routes.js` name an icon from `icons.js` (`icon: "cart"`), not an emoji.

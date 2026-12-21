# 0032 - Visual identity, light and dark theme

- **Status:** Accepted
- **Superseded in part by 0035** (2026-12-21): the sidebar's colors, the page background of the light theme, the top
  bar and the sidebar logo; see `0035-sidebar-surface-card.md`.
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
| `--bg` | `#F3F5F7` | `#0A0D11` | page background (light: superseded by 0035, `#EBEEF2`) |
| `--surface` | `#FFFFFF` | `#11161C` | cards, top bar, inputs |
| `--surface-2` | `#F7F9FA` | `#161C23` | table headers, search boxes |
| `--border` | `#E2E7EB` | `#232B34` | lines |
| `--text` | `#0E141A` | `#E8EDF1` | text |
| `--muted` | `#5A6672` | `#94A1AE` | secondary text |
| `--primary` | `#0A7AA3` | `#1DA0CE` | primary buttons, active tab |
| `--on-primary` | `#FFFFFF` | `#090B0E` | text on a primary button |
| `--primary-soft` | `#E4F4FA` | `#0E2B37` | icon tiles, selected rows |
| `--link` | `#0A7AA3` | `#4CC0E6` | links (light: superseded by 0035, `#086588`) |
| `--nav-bg` | `#0B0F14` | `#06080B` | sidebar (dark in both themes). **Superseded by 0035:** the `--nav-*` tokens are in 0035 |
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
- The module groups of the sidebar: a page opens with only the group of the screen shown. Going to a screen of
  another group opens that group and closes the one opened for the previous screen, unless the user opened it; a
  group the user opens stays open, and one they close stays closed while they stay on its screens, until the next
  page load or sign-out. Nothing is stored between page loads.
- Logo: `brand/logo-on-dark.svg` (white text) in the sidebar and on the dark half of the login screen;
  `brand/icon.svg` when collapsed and on a phone. Printed documents (invoices) keep the company logo, not this one.
  (**Superseded by 0035** for the sidebar: `logo-on-light.svg` in the light theme; the login keeps `logo-on-dark.svg`.)

Implementation details fixed with PR 1:
- `static/js/icons.js` and `static/js/theme.js` import nothing. `icon(name, size)` returns the svg string;
  `<span data-icon="name">` placeholders in `index.html` are filled by `paintIcons()`.
- Translated `aria-label`/`title` on icon-only buttons use `data-i18n-aria="key"`.
- Help sits in the sidebar footer (`foot: true` on its `MENU` entry).
- On a phone, EN/FR and the theme switch are in the drawer; the top bar keeps company, theme, avatar and sign out. (2026-12-21: the company box was removed from the top bar at the user's request; it was a fixed placeholder, the ERP has one company, whose name is in the company profile of System settings.)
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

Implementation details fixed with PR 3 (layout, lists, phone):
- Floating sidebar from 761 px: a card `--radius-nav` (16 px) at `--nav-gap` (12 px) from the window's edges, with
  `--shadow-nav` (a shadow in light, a faint line in dark), still `--nav-bg` in both themes; the menu scrolls inside
  it. (**Superseded by 0035** for the colors and `--shadow-nav`: a surface card in both themes.) The active entry is a pill (`border-radius: 999px`, `--nav-active-bg`); sub-entries are indented by a margin,
  so the pill starts under the text, not at the sidebar's edge. Collapsed (72 px) is unchanged; the phone drawer
  (760 px and below) stays edge to edge.
- One menu entry is marked, never two: `activeMenuEntry(path, routes)` in `routes.js` (the entry of the screen,
  else the longest entry the path is under; `/gl/projects` marks Projects, not also `/gl`).
- Pager: `static/js/pager.js` (`pagerHtml(page, pages)`, `bindPager(root, page, go)`): "Page x of y" on the left,
  ‹ 1 2 3 … 32 › on the right, at most 7 items (first and last always, "…" for a gap), the current page in
  `--primary` with `aria-current="page"`, prev/next as chevron icons with translated `aria-label`s. Every screen with
  a pager uses it (the generic lists and the audit log); the records count stays in the toolbar.
- List actions: `R.listActions[].icon` puts an icon before the text. Export buttons show the `download` icon.
- Export CSV on every generic list (`R.noExport` to leave it out), for whoever can open the list. There is no
  generic server export, so the browser builds it (`static/js/csv.js`): it reads the search, filters and sort taken
  when the button is clicked (a snapshot), 500 records a time (the server's largest page), up to 20,000 (beyond: the
  first 20,000 and a longer toast giving the number written); one export per list at a time (its button stays disabled, also after a
  re-render); nothing is downloaded once the user has left the screen. The columns are the list's, headers
  translated, each value as the list shows it with the HTML removed; UTF-8 with BOM, comma, CRLF, RFC 4180 quoting.
  `=` `+` `-` `@` tab: prefixed with `'` unless the whole value is a number (`PLAIN_NUMBER`: the money and number
  formats of both languages, e.g. `-$1,234.50`, `-1 234,50 $`, `+5 %`), so no formula runs in a spreadsheet.
  File name `<resource key>-<yyyy-mm-dd>.csv`. Screens with their own server
  export (audit, PPV, traceability, privacy) keep it.
- Phone (600 px and below), generic lists: each row is a card, the first column as its title and the others as
  "label: value" lines (`data-label` = the translated header; an empty value is left out), clickable like the row;
  `R.cardTitle` (a column's field) names the title when the first column is a badge (the setup matrix). The headers
  are hidden, so a "Sort by" select (column and direction; "Sort by" itself while the list is sorted on no column)
  sits in the toolbar.
- A phone card shows its title and at most 4 fields (`static/js/cards.js`, `cardLayout(R)`): `R.cardFields` (column
  fields, in that order) names the ones that identify and matter, else the first 4 columns after the title; the title
  is never repeated, the other columns are hidden on the card only (the desktop table and the CSV keep them all).
  `R.cardTitleOr` titles a row whose title is empty: sales invoices are titled by the invoice number
  (`cardTitle: "cInvoiceNo"`), a draft, which has none yet, by its draft number (`cardTitleOr: "iNo"`).
- Lists by keyboard: a row that opens a record has `tabindex="0"`, Enter opens it, a `--primary` focus ring. After a
  pager click the focus is on the current page's button; after the phone sort, on the select. A page past the last
  one shows the last page. `toast(msg, kind, ms)` takes how long it stays. Tablet (601-1024 px):
  the table stays and scrolls inside `.table-wrap`, never the page.
- Phone, forms: one column (two from 761 to 1100 px), the page-head actions wrap under the title, the `.form-bar`
  buttons share the width, a `.card-head` wraps.
- Phone, document lines (0031, every `table.grid.lines`): each line is a card, the label above each input
  (`data-label` on each cell), the delete button in its top-right corner, the accounting row attached under its card,
  totals below. The desktop grid is unchanged.
- A tab bar wider than the window scrolls by itself (`overflow-x: auto`); its base line is an inset shadow, so the
  scroll box does not clip the active tab's line. No screen scrolls the page sideways at 390 or 820 px.

## Rejected alternatives
- Light sidebar: the brand board shows the logo on ink; a dark sidebar keeps the identity in both themes.
  (**Superseded by 0035:** the user chose the surface-card sidebar in both themes on 2026-12-21.)
- Brand blue `#1DA0CE` for buttons in the light theme: fails contrast with white text.
- Google Fonts CDN: an outside request on every page, and the app is to be hosted in Canada for Law 25.
- An icon font or a library: one small module of SVG paths is enough and needs no build step.

## Consequences
- New CSS uses the variables; a hard-coded color in a rule is a review finding.
- A new screen is checked in both themes and at phone width.
- `MENU` entries in `routes.js` name an icon from `icons.js` (`icon: "cart"`), not an emoji.

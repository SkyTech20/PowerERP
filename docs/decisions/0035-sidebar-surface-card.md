# 0035 - Sidebar as a surface card in both themes

- **Status:** Accepted. Supersedes 0032 in part: the sidebar rules (its ink colors, `--nav-bg` "dark in both
  themes", the sidebar logo, the rejected alternative "Light sidebar"), the light page background and the light
  link color. Everything else in 0032 stands.
- **Date:** 2026-12-21
- **Decided by:** user. Shown three light-theme prototypes, they chose option A, after the black floating sidebar
  looked out of place in the light theme ("menu preto flutuando", "tudo muito branco", the white band of the top
  bar). They also asked for the same layout in the dark theme, so the two themes do not differ.

## Context
After PR 3 (0032) the sidebar was a floating ink card (`--nav-bg` `#0B0F14`) in both themes. In the light theme it
was a black block next to white cards on an almost white page, with a white top bar band: the user found it
strange. In the dark theme the near-black sidebar (`#06080B`) did not match the cards (`#11161C`) either.

## Decision
The sidebar is a floating **surface** card in both themes, like the content cards; the brand ink is used only on
the brand half of the login screen.

- From 761 px: the card keeps 0032's shape (`--nav-gap` 12 px from the window's edges, `--radius-nav` 16 px, the
  menu scrolls inside, the active entry is a pill, sub-entries indented, collapsed 72 px unchanged). Its background
  is `--surface`, with a 1 px ring in `--border` and a soft shadow (`--shadow-nav`, a box-shadow: no width change).
- On a phone (760 px and below) the drawer stays edge to edge, in the same colors.
- Top bar from 761 px: no band. It is the page background (opaque, the page scrolls under it), no bottom border; its
  controls start at the top padding `--nav-gap`, level with the sidebar card's top, and its sides are `--page-x`,
  level with the cards' edges. On a phone it keeps its surface band and border.
- The light page background goes one step darker (`#EBEEF2`), so the white cards and the white sidebar stand apart.
- The active entry's dot: `--primary` in the light theme (yellow is never a mark on white, 0032); the brand yellow
  in the dark theme (11.9:1 on the dark pill, and the one touch of the accent left in the shell).
- Logo pair: the sidebar has two `<img class="logo-full">` in `index.html`, `logo-on-light.svg` (dark text) with
  `when-light` and `logo-on-dark.svg` (white text) with `when-dark`; `html[data-theme]` shows one. The inline
  `<head>` script sets `data-theme` before the page paints (the user's choice, else the system), and `theme.js`
  keeps it up to date, so there is no flash and the logo follows the toggle. Not CSS `content:`. The login's ink half
  keeps `logo-on-dark.svg`; `icon.svg` when collapsed and in the phone top bar.
- `<meta name="theme-color">` (the browser's bar on a phone) follows the theme: the phone top bar's color,
  `--surface` (`#FFFFFF` / `#11161C`). The meta comes before the head script, which sets it; `applyTheme()` in
  `theme.js` (`THEME_COLOR`) changes it with the theme.
- The brand ink keeps its own tokens, `--ink`, `--on-ink`, `--on-ink-2`, `--on-ink-muted`, used only by the login's
  brand half. The roles screen's menu preview (`.rl-nav`) is a picture of the sidebar: it follows the `--nav-*`
  tokens, framed by a 1 px `--nav-line`.
- Blue text on the grey page uses `--primary-text` (active tab, help contents); the light `--link` is `#086588`,
  because `#0A7AA3` is only 4.17:1 on `#EBEEF2`.

Tokens (`static/styles.css`):

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | `#EBEEF2` (was `#F3F5F7`) | `#0A0D11` | page background, top bar from 761 px |
| `--primary-text` | `#086588` | `#1DA0CE` | the brand blue as a text on the page background |
| `--link` | `#086588` (was `#0A7AA3`) | `#4CC0E6` | links |
| `--nav-bg` | `#FFFFFF` | `#11161C` | the sidebar (= `--surface`) |
| `--nav-head` | `#0E141A` | `#E8EDF1` | top entries, group headers |
| `--nav-text` | `#3E4954` | `#C5CED6` | sub-entries |
| `--nav-muted` | `#5A6672` | `#94A1AE` | icons, section labels, inactive EN/FR |
| `--nav-faint` | `#5F6B77` | `#8794A1` | locked entries, chevrons, dimmed groups |
| `--nav-hover` / `--nav-hover-text` | `#EEF2F5` / `#0E141A` | `#1C232B` / `#E8EDF1` | entry under the pointer |
| `--nav-active-bg` | `#E4F4FA` | `#0E2B37` | the active pill (`--primary-soft`) |
| `--nav-active-text` / `--nav-active-icon` | `#086588` / `#0A7AA3` | `#4CC0E6` / `#4CC0E6` | the active entry |
| `--nav-dot` | `#0A7AA3` | `#FFE900` | the active entry's dot |
| `--nav-line` | `#E2E7EB` | `#232B34` | lines inside the sidebar |
| `--nav-card` / `--nav-seg-on` | `#F7F9FA` / `#FFFFFF` | `#161C23` / `#232B34` | phone drawer: EN/FR and theme buttons, the selected segment (raised with `--shadow-seg`, and `aria-pressed`) |
| `--nav-scroll` | `#9AA5B1` | `#4B5663` | the menu's scrollbar thumb |
| `--shadow-nav` | 1 px `#E2E7EB` ring + `0 4px 14px` rgba(14,20,26,.06) | 1 px `#232B34` ring + `0 4px 14px` rgba(0,0,0,.35) | the floating card |
| `--ink` / `--on-ink` / `--on-ink-2` / `--on-ink-muted` | `#090B0E` / `#FFFFFF` / `#AEB8C2` / `#8794A1` | same | the login's brand half only |

Contrast (WCAG 2, measured; AA is 4.5 for text, 3 for graphics):

| State | Light (on `#FFFFFF`) | Dark (on `#11161C`) |
|---|---|---|
| Group header / top entry | 18.52 | 15.42 |
| Sub-entry | 9.19 | 11.40 |
| Icons, section labels | 5.87 | 6.90 |
| Locked entry, dimmed group | 5.45 | 5.87 |
| Dimmed group under the pointer (on `--nav-hover`) | 4.84 | 5.12 |
| Hover text on `--nav-hover` | 16.46 | 13.45 |
| Header of the active screen's group | 6.51 | 8.65 |
| Active text on the pill | 5.77 | 7.04 |
| Active icon / dot on the pill (graphics) | 4.30 / 4.30 | 7.04 / 11.91 |
| Phone EN/FR: selected / other | 6.51 / 5.56 | 6.81 / 6.51 |
| On the page background: `--muted` | 5.04 | 7.39 |
| On the page background: active tab (`--primary-text`) | 5.59 | 6.46 |
| Login brand half: pitch / "powered by" | 9.79 / 6.36 on `--ink` | same |

`--faint` (`#6B7682`) is 3.98 on the light `#EBEEF2`: it is used only on surfaces (input placeholders, KPI cards),
never on the page background; keep it so.

## Rejected alternatives
- Option B, the ink sidebar flush to the window's left edge (not floating), in the light theme only: removes the
  "floating black block" but keeps a heavy black column against the white cards, and the two themes would differ in
  layout.
- Option C, the ink floating card kept, on a clearly grey page with a floating white top bar: the sidebar is still
  the one black object on a light screen; the user found the black card itself the problem.
- An ink sidebar in the dark theme only (option A in light, ink in dark): the user asked for the same layout in both
  themes; the near-black `#06080B` also did not match the dark cards.
- Swapping the logo with CSS `content: url(...)`: not a real image swap (alt text, loading); two `<img>` driven by
  `data-theme` are simple and set before paint.

## Consequences
- The sidebar, the phone drawer and the roles preview take their colors only from the `--nav-*` tokens above; a new
  sidebar state adds a token in both themes and is measured against `--nav-bg`.
- `--ink` and `--on-ink*` are for the login's brand half only; do not use them in the app shell.
- Blue text on the page background uses `--primary-text` (or `--link`), not `--primary`, in the light theme.
- A theme-specific image is a `when-light` / `when-dark` pair, not CSS `content:`.
- `THEME_COLOR` in `theme.js` and the two colors in the `<head>` script of `index.html` stay equal to `--surface`
  (`tests/js/icons.test.mjs` checks it).

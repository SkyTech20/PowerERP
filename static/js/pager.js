/* PowerERP: The numbered pager of the lists: ‹ 1 2 3 … 32 › (docs/decisions/0032). */
import { $$, esc, t } from "./core.js";
import { icon } from "./icons.js";

// The pages shown, at most 7 items: all of them up to 7 pages; else the first and the last always, the current one
// with its neighbours, and "…" for the pages left out (near an end, the 5 pages of that end).
export function pageItems(page, pages) {
  const n = Math.max(1, pages), p = Math.min(Math.max(1, page), n);
  const range = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => a + i);
  if (n <= 7) return range(1, n);
  if (p <= 4) return [...range(1, 5), "…", n];
  if (p >= n - 3) return [1, "…", ...range(n - 4, n)];
  return [1, "…", p - 1, p, p + 1, "…", n];
}

// The pager: "Page x of y" and the buttons. Each button carries data-page; bindPager() makes them work.
export function pagerHtml(page, pages) {
  const n = Math.max(1, pages);
  const btn = (to, label, html, extra = "") => `<button type="button" class="pg" data-page="${to}" aria-label="${esc(label)}" ${extra}>${html}</button>`;
  const items = pageItems(page, n).map((x) => (x === "…"
    ? `<span class="pg-gap" aria-hidden="true">…</span>`
    : btn(x, t("common.goPage", { p: x }), String(x), x === page ? 'aria-current="page"' : "")));
  return `<nav class="pager" aria-label="${esc(t("common.pagination"))}"><span class="pager-info">${esc(t("common.page", { p: page, n }))}</span>
    <div class="pages">${btn(page - 1, t("common.prevPage"), icon("chevron-left", 16), page <= 1 ? "disabled" : "")}${items.join("")}${btn(page + 1, t("common.nextPage"), icon("chevron-right", 16), page >= n ? "disabled" : "")}</div></nav>`;
}

// go(page) is called with the page of the button clicked (never the current one)
export function bindPager(root, page, go) {
  $$(".pager [data-page]", root).forEach((b) => b.addEventListener("click", () => {
    const to = Number(b.dataset.page);
    if (to !== page && to >= 1) go(to);
  }));
}

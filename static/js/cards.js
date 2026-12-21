/* PowerERP: What a list shows on a phone, where each row is a card (docs/decisions/0032). A leaf module: it imports
   nothing. The desktop table and the CSV export keep every column. */

export const CARD_FIELDS = 4; // the fields under the title of a card

// { title, fields } for a resource: title, R.cardTitle (a column's field: when the first column is a badge) else the
// first column; fields, R.cardFields (the columns that identify and matter, in that order) else the first columns
// after the title; at most CARD_FIELDS of them, never the title again, never a field that is not a column.
// titleOr, R.cardTitleOr: the column that titles a row whose title is empty (a draft sales invoice has no number
// yet: its draft number), never one of the fields; null without it.
export function cardLayout(R) {
  const cols = R.columns.map((c) => c.f);
  const title = R.cardTitle && cols.includes(R.cardTitle) ? R.cardTitle : cols[0];
  const rest = cols.filter((f) => f !== title);
  const wanted = R.cardFields ? R.cardFields.filter((f) => rest.includes(f)) : rest;
  const fields = wanted.filter((f, i) => wanted.indexOf(f) === i).slice(0, CARD_FIELDS);
  const titleOr = R.cardTitleOr && rest.includes(R.cardTitleOr) && !fields.includes(R.cardTitleOr) ? R.cardTitleOr : null;
  return { title, fields, titleOr };
}
// The field that titles this row's card: the title, or titleOr when the title is empty.
export const cardTitleOf = (card, r) => (card.titleOr && String(r[card.title] ?? "").trim() === "" ? card.titleOr : card.title);

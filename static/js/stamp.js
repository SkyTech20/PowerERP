/* PowerERP: a date-time of the API on screen (wave 8, UI report B-06). The API writes its timestamps in the COMPANY's
   time zone, with their offset ("2026-12-23T06:18:00-05:00": records/service.py ts_out, quotes.py _iso). They are
   shown as that wall-clock time, never moved to the browser's zone: a user in another zone sees the same moment as
   the company and the documents, and the CRM history, the activities and the quotes show an event identically.
   One format for every screen, in the user's language (fr-CA / en-CA, short date and time). Pure (no DOM): the node
   tests import it. */
// fmtStamp lives in core.js (fmtDateTime uses it for every screen); this module keeps the CRM and quote imports.
import { fmtStamp as stampOf } from "./core.js";

export const fmtStamp = stampOf;

// The day of a timestamp as written (the company's day): "2026-12-23"
export const stampDay = (v) => (v ? String(v).slice(0, 10) : "");

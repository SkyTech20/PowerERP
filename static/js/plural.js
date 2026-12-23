/* PowerERP: singular and plural of the texts that hold a count (UI report A-16). The functions live in core.js (t()
   uses them, and core.js stays a leaf module); this module keeps the imports of the screens and the tests. */
import { countOf as count, isSingular as singular, pluralKey as keyOf } from "./core.js";

export const countOf = count;
export const isSingular = singular;
export const pluralKey = keyOf;

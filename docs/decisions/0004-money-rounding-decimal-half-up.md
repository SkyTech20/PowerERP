# 0004 - Money is rounded with Decimal, half away from zero; how typed numbers are read

- **Status:** Accepted. Partly superseded by 0048 (the average cost is stored with 10 decimals, shown with 4)
- **Date:** 2026-11-29
- **Decided by:** user (fix all review findings), orchestrator

## Context
`powererp/core/values.py` rounded with `round(float(v) + 1e-9, 2)`: binary floats, and the `+1e-9` pushed negative
halves the wrong way (`amount(-0.125)` gave `-0.12`, a credit note did not mirror its invoice). `money` and
`qty_text` used `f"{x:.2f}"` (round half even on the binary value).

## Decision
Every rounding helper goes through `round_half_up(value, places) -> Decimal` (`decimal.ROUND_HALF_UP`: half away
from zero, so `amount(0.125) == "0.13"`, `amount(-0.125) == "-0.13"`, `amount(-2.345) == "-2.35"`; a zero result is
never `-0.00`). The string in / out API is unchanged:

| helper | result |
|---|---|
| `amount(v)` | 2 decimals, `"12.50"` |
| `money(v)` | 2 decimals, from anything typed |
| `unit_cost(v)` | 4 decimals rounded, trailing zeros removed down to 2 (`"1.2346"`, `"2.00"`) |
| `quantity(v)` | 4 decimals at most, `"12"`, `"0.125"` |
| `qty_text(v)` | `"12"` or 2 decimals |
| `to_decimal(v)` | the `Decimal` of a number or of a typed amount (0 when none) |

Inputs: `Decimal` and `int` are used as they are; a `str` goes through `decimal_text`; a `float` is first rounded to
8 decimals (half up), which absorbs the binary error of a computed value (`0.7 * 0.15` is `0.10499999999999998`,
gives `"0.11"`) the same way for positive and negative values. NaN / infinity count as 0. New code computes money in
`Decimal` (or text) and calls these helpers once, at the end.

**What `decimal_text` accepts** (the server's number parsing; the front-end `num()` will be aligned on it):
1. Every character other than the digits, `,`, `.` and `-` is removed (currency signs, spaces, letters):
   `"$12.50"`, `"12,50 $"`, `"1 234.5"`.
2. A value is negative when it starts with `-` (after step 1); any other `-` is dropped.
3. Both `,` and `.` present: the one that comes last is the decimal separator, the other is a thousands separator
   (`"1.234,56"` -> `1234.56`, `"1,234.56"` -> `1234.56`).
4. Only `,`: one comma is the decimal separator (`"1,5"` -> `1.5`, Quebec / FR); several commas are thousands
   separators (`"1,234,567"` -> `1234567`). Note: `"1,234"` is therefore `1.234`, not 1234.
5. Several `.` (and no `,`): the last one is the decimal separator, the others are dropped.
6. No digit left: the `default` (`"0"`, or what the caller gives).

## Rejected alternatives
- Keeping `+1e-9`: wrong for negatives, and a hidden epsilon in every amount.
- `round()` / f-strings: round half even on binary floats (`round(2.675, 2) == 2.67`).
- Parsing `"1,234"` as one thousand two hundred thirty-four: French-Canadian users type `"1,5"` for 1.5; kept as is.

## Consequences
Use `amount` / `unit_cost` / `round_half_up` for every calculated amount; never `round(x + 1e-9, 2)`. Still to
align by the module developers: `round(... + 1e-9, 2)` for the taxes in
`powererp/integrations/powerware/requisitions.py` and `powererp/modules/inventory/replenishment.py`, and the
front-end `num()` (on the rules above).

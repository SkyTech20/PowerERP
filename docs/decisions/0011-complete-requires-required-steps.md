# 0011 - Completing an order needs every required step done

- **Status:** Accepted
- **Date:** 2026-11-29
- **Decided by:** orchestrator default decision (production review M6), powererp-developer

## Context
An order could be completed while required steps of its recipe (HACCP / ISO control points marked `lRequired`) had
never been recorded; only a critical "block" deviation stopped it.

## Decision
`complete` is refused (409 `steps_missing`, detail = the steps) while a required step that applies is not `done`
(`StepRecordService.check_complete`). A step whose condition does not apply and has no record (`skipped`) does not
count. A step in deviation is not done. The check runs on the locked order (0003).

## Rejected alternatives
- A warning only: the record of a control point would stay optional in practice.
- A permission to complete anyway: no use case yet; can be added later as a new decision.

## Consequences
Tests and demo flows that complete orders must record their required steps first.

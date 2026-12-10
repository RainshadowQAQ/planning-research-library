# Agent Instructions — Planning Research Library

## Verification
- Backend tests: `.venv/bin/python -m pytest -q`
- Frontend syntax: `node --check web/*.js`
- Never leak local filesystem `path` values in API responses; never let `PLANNING_TEST_MODE=1` touch `.data` or `.data-library`.

## Hong Kong Planning Domain Invariants
1. **Source-attributed claims, not single truth**: Every site parameter is a claim scoped by time, stage, boundary, and source. Never merge conflicting or different-stage values (e.g., committee discussion vs. decision), never auto-pick latest/largest, and never convert unknowns into zero or N/A.
2. **Four non-substitutable evidence chains**: (1) OZP & Notes (paired by exact plan version), (2) Planning Applications & Decisions (full case no., roles/dates separated), (3) Buildings Ordinance records (BRAVO/BIC), (4) Lands Lease & Approvals (PRN/IRIS/waivers). Absence in public search ≠ non-existence; re-reading one source ≠ independent corroboration.
3. **Extraction & calculation traps**: Read tables with footnotes; never derive exact statutory limits from approximate/rounded figures or missing denominators; never conflate applicant proposals with statutory limits or BH `m` / `mPD` / storeys.
4. **Immutability & human review audit**: Raw originals, sample files, and `citations[*].excerpt` are immutable—never overwrite them with human edits or notes. Store practitioner reviews as an **append-only** event log preserving original vs. edited values. Confirming a claim never auto-closes open research issues; soft-removed items must stay removed across reloads and support restore.
5. **Product boundary**: Research aid only—never make final professional judgements, never auto-login/purchase restricted records, and keep PDF text-layer anchoring deterministic (never trust model coordinates).

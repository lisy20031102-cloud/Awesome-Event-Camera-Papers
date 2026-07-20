# Initial verified backfill — 2026-07-17

## Scope and result

This bootstrap pass contains a deliberately bounded, auditable CVPR seed rather
than an unreviewed keyword dump. It adds **45** unique, officially published
CVPR proceedings papers from the CVF Open Access listings and individual
official paper pages.

| Dimension | Count |
| --- | ---: |
| 2024 | 8 |
| 2025 | 15 |
| 2026 | 22 |
| Event Camera catalog memberships | 34 |
| Visual SNN catalog memberships | 14 |
| Dual-catalog papers | 3 |
| CVPR | 45 |
| Official CVF evidence records | 45 |
| Public records with DOI/arXiv-only evidence | 0 |

The dual-catalog records are *SpikeTrack*, *EventGait*, and *SDTrack* (CVPR
2026). Every
public record has status `published`, source `cvf`, and an official CVF paper
page used for both `paper_url` and `evidence_url`.

## Provenance and collection log

The reproducible reviewed input is
[`data/backfill/cvf-audit.yml`](../../data/backfill/cvf-audit.yml), a
**bounded seed** rather than a complete cross-venue audit. It records each
selected paper's CVF official page, title, author list, catalog membership,
task, modality, and explicit inclusion decision. `scripts/backfill.py` loads
that manifest directly, so there is no duplicate Python seed list. Running the
script does not depend on a credential or an arXiv venue claim:

```bash
python scripts/backfill.py --write
python scripts/backfill.py --verify-live
```

Official listing pages manually checked on 2026-07-17:

- `https://openaccess.thecvf.com/CVPR2024?day=all`
- `https://openaccess.thecvf.com/CVPR2025?day=all`
- `https://openaccess.thecvf.com/CVPR2026?day=all`

The opt-in integration test independently calls all eight configured source
adapters with one supported year and one bounded HTTPS request. It accepts an
actual candidate count or an explicit structured error, and is disabled unless
`EVENT_PAPERS_LIVE_TESTS=1`, so offline CI never depends on an external service.

## Data-quality audit

- **Identity:** the acceptance test requires unique DOI, arXiv, or normalized
  title identities; this seed uses unique normalized titles.
- **Status/evidence:** all 45 source rows are official CVF proceedings entries,
  not discovery-index or preprint claims. No journal/publisher promotion was
  performed in this pass.
- **Membership:** every public row belongs to at least one catalog; 34 are
  event-camera records, 14 are visual-SNN records, and SpikeTrack/EventGait/
  SDTrack are in both.
- **Duplicates:** no exact or fuzzy duplicate was retained. The three overlaps
  are intentionally canonical records rendered in both indexes.
- **Links:** URL reachability is diagnostic only. The initial pass did not
  remove a record because of a transient link-check failure.
- **Manual review:** checked source/year/venue for every seed and spot-checked
  all dual-catalog and SNN selections against the official proceedings title.

## Review queue and source limitations

`data/review_queue.yml` is schema-valid and intentionally empty. This bounded
pass only materialized records that had already been reviewed against official
proceedings pages; it did not ingest arXiv, DBLP, OpenAlex, Crossref, OpenReview,
PMLR, or ECVA candidates into the bootstrap data. Consequently there is no
unresolved candidate to retain. Future collector output with no qualifying
evidence is handled by the pipeline and is written to the queue with a machine-
readable reason.

The opt-in live harness independently instantiates CVF, ECVA, OpenReview,
PMLR, Crossref, OpenAlex, DBLP, and arXiv collectors with a real
`CachedHttpClient(httpx.Client(trust_env=False))`, one supported year, short
timeouts, and one retry. Each source receives a one-request budget: it returns
an actual candidate count or a structured timeout, parsing, or pagination-limit
error. This is deliberately a bounded connectivity contract, not an exhaustive
cross-venue audit. No network failure is converted into a publication claim.
The monthly workflow will retry the broader configured collectors and report
source-specific errors without promoting unverified candidates.

## Validation evidence

RED before collection:

```text
$ python -m pytest tests/integration/test_backfill.py -q
1 failed, 1 passed
AssertionError: the initial verified catalog must not be empty
```

GREEN after collection:

```text
$ python scripts/backfill.py --write
wrote 45 reviewed CVF proceedings records

$ python -m pytest -q
122 passed, 1 skipped

$ event-papers validate
Configuration, canonical data, and generated files are valid.

$ event-papers render
Rendered 2 generated file(s).

$ ruff check src tests scripts && ruff format --check src tests scripts && mypy src
All checks passed!
42 files already formatted
Success: no issues found in 23 source files
```

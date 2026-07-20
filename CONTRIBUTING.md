# Contributing

Thank you for improving this verified index of Event Camera and visual SNN papers.

## Submit a missing paper

Use the [missing-paper issue form](.github/ISSUE_TEMPLATE/missing-paper.yml) for a paper that is absent or needs correction. Every public-list proposal must include:

- Original English title, venue, year, and target catalog(s);
- A paper URL; and
- An official acceptance or publication evidence URL, such as proceedings, an official venue page, publisher page, or DOI record.

An arXiv page, OpenAlex record, DBLP record, or other discovery source can help find a paper, but cannot by itself prove that it was accepted or published. Candidates without qualifying evidence are kept in `data/review_queue.yml` until a maintainer can verify them. They are not rendered in the public README files.

## Submit a pull request

1. Fork the repository and create a focused branch.
2. Update canonical data or code; do not hand-edit generated README files.
3. Explain the official evidence and catalog membership in the pull request.
4. Run the local validation commands below and include relevant results.

Use [Conventional Commits](https://www.conventionalcommits.org/): for example, `feat: add verified event paper`, `fix: correct venue evidence`, or `docs: clarify contribution workflow`.

## Local setup and validation

```bash
python -m venv .venv
. .venv/bin/activate  # PowerShell: .venv\\Scripts\\Activate.ps1
python -m pip install -e '.[dev]'
event-papers validate
event-papers render
pytest -q
ruff check src tests
ruff format --check src tests
mypy src
```

After editing canonical data, regenerate the public indexes with `event-papers render` and include the generated README changes in the same pull request. The monthly workflow creates reviewable pull requests; it never merges them automatically. Each run writes a deterministic project-local report under `reports/monthly/YYYY-MM.md` (or the explicit `event-papers update --report-path` target); this report is the pull request body and is committed with the canonical changes.

Classification terms live in `config/keywords.yml`. Exceptional visual-SNN title matches must use the narrowly scoped `visual_snn_title_overrides` list: an override is normalized for exact title equality and still requires a configured visual venue, so it must never be used as a broad keyword.

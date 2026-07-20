"""Pure normalization helpers for paper identity and deduplication."""

import re
import unicodedata


_ARXIV_URL_PREFIX = re.compile(r"^https?://arxiv\.org/(?:abs|pdf)/", re.IGNORECASE)
_ARXIV_PREFIX = re.compile(r"^arxiv:\s*", re.IGNORECASE)
_ARXIV_VERSION = re.compile(r"v\d+$", re.IGNORECASE)
_DOI_URL_PREFIX = re.compile(r"^https?://(?:dx\.)?doi\.org/", re.IGNORECASE)
_DOI_PREFIX = re.compile(r"^doi:\s*", re.IGNORECASE)
_NON_SLUG = re.compile(r"[^a-z0-9]+")


def _nfkc(value: str) -> str:
    return unicodedata.normalize("NFKC", value).strip()


def normalize_title(title: str) -> str:
    """Return a Unicode-normalized, lowercase title for deterministic matching."""

    punctuation_as_space = "".join(
        " " if unicodedata.category(character).startswith("P") else character
        for character in _nfkc(title)
    )
    return " ".join(punctuation_as_space.lower().split())


def normalize_doi(doi: str) -> str:
    """Remove a DOI label or resolver URL and normalize case."""

    normalized = _nfkc(doi)
    normalized = _DOI_PREFIX.sub("", normalized)
    normalized = _DOI_URL_PREFIX.sub("", normalized)
    return normalized.strip().lower()


def normalize_arxiv_id(arxiv_id: str) -> str:
    """Remove arXiv labels, resolver URLs, and revision suffixes."""

    normalized = _nfkc(arxiv_id)
    normalized = _ARXIV_PREFIX.sub("", normalized)
    normalized = _ARXIV_URL_PREFIX.sub("", normalized)
    normalized = normalized.removesuffix(".pdf")
    return _ARXIV_VERSION.sub("", normalized).lower()


def paper_id(venue: str, year: int, title: str) -> str:
    """Build a readable, stable repository identifier for a paper."""

    parts = (normalize_title(venue), str(year), normalize_title(title))
    return _NON_SLUG.sub("-", "-".join(parts)).strip("-")

"""Deterministic catalog classification for paper candidates."""

from dataclasses import dataclass

from event_camera_papers.config import KeywordConfig
from event_camera_papers.models import Catalog, PaperCandidate
from event_camera_papers.normalization import normalize_title


_VISUAL_MODALITIES = frozenset({"image", "video", "visual"})
_VISUAL_VENUES = frozenset({"CVPR", "ICCV", "ECCV", "WACV", "BMVC"})
_TITLE_EVENT_CAMERA_SIGNALS = (
    "event camera",
    "event cameras",
    "event-guided",
    "event guided",
    "event streams",
    "event stream",
    "event-based vision",
    "event based vision",
    "event-based",
    "event based",
)
_VISUAL_SNN_PATTERNS = ("spiking transformer", "spiking neural", "spiking neuron")


@dataclass(frozen=True)
class ClassificationResult:
    """Deterministic catalog memberships and the evidence that produced them."""

    catalogs: set[Catalog]
    tasks: set[str]
    modalities: set[str]
    score: int
    reasons: dict[Catalog, tuple[str, ...]]


def _matching_terms(text: str, terms: tuple[str, ...]) -> tuple[str, ...]:
    matches = {
        normalized
        for term in terms
        if (normalized := normalize_title(term))
        and (f" {normalized} " in f" {text} " or f" {normalized}s " in f" {text} ")
    }
    # Configurations may intentionally list singular and plural spellings.  One
    # match is enough for deterministic reasoning output; retain the singular
    # spelling when both describe the exact same phrase.
    return tuple(
        sorted(term for term in matches if not (term.endswith("s") and term[:-1] in matches))
    )


def classify_candidate(candidate: PaperCandidate, keywords: KeywordConfig) -> ClassificationResult:
    """Classify one candidate from its normalized title and optional abstract.

    Event-camera and visual-SNN memberships are evaluated independently. A
    negative context is dominant for event-camera membership only if no
    configured event-camera term appears in the normalized title. Visual-SNN
    still requires both a spiking-network term and a visual task or modality.
    """

    title = normalize_title(candidate.title)
    text = normalize_title(" ".join(part for part in (candidate.title, candidate.abstract) if part))
    configured_event_terms = _matching_terms(text, keywords.event_camera)
    vision_terms = _matching_terms(text, keywords.vision)
    is_visual_venue = candidate.venue in _VISUAL_VENUES
    if is_visual_venue:
        vision_terms = tuple(sorted((*vision_terms, "visual")))
    # These are deliberately multi-word, camera/vision-context signals.  A bare
    # "event-based" is guarded below by negative context; stream language also
    # needs visual context unless it came from an explicitly visual venue.
    contextual_event_terms = _matching_terms(text, _TITLE_EVENT_CAMERA_SIGNALS)
    if not vision_terms and candidate.venue not in _VISUAL_VENUES:
        contextual_event_terms = tuple(
            term for term in contextual_event_terms if term not in {"event stream", "event streams"}
        )
    title_event_terms = tuple(
        sorted(
            set(_matching_terms(title, keywords.event_camera))
            | set(_matching_terms(title, _TITLE_EVENT_CAMERA_SIGNALS))
        )
    )
    event_terms = tuple(sorted(set(configured_event_terms) | set(contextual_event_terms)))
    configured_snn_terms = _matching_terms(text, keywords.visual_snn)
    contextual_snn_terms = _matching_terms(text, _VISUAL_SNN_PATTERNS)
    # Avoid reporting a derived stem when the configured complete phrase is
    # already present (e.g. ``spiking neural`` vs ``spiking neural network``).
    contextual_snn_terms = tuple(
        term
        for term in contextual_snn_terms
        if not any(term in configured for configured in configured_snn_terms)
    )
    if is_visual_venue:
        title_override = normalize_title(candidate.title) in {
            normalize_title(override) for override in keywords.visual_snn_title_overrides
        }
        contextual_snn_terms = tuple(
            sorted(
                set(contextual_snn_terms)
                | set(_matching_terms(text, ("spiking",)))
                | ({"configured title override"} if title_override else set())
            )
        )
    snn_terms = tuple(sorted(set(configured_snn_terms) | set(contextual_snn_terms)))
    negative_terms = _matching_terms(text, keywords.negative)

    catalogs: set[Catalog] = set()
    reasons: dict[Catalog, tuple[str, ...]] = {}
    event_reasons = [f"event_camera:{term}" for term in event_terms]
    strong_event_terms = tuple(
        term for term in event_terms if term not in {"event based", "event-based"}
    )
    if event_terms:
        # Generic "event-based" is useful for official CV proceedings but is
        # not sufficient in a negative non-vision context (NLP/audio/etc.).
        # A concrete camera/stream term remains authoritative even in a title.
        generic_event_only = not strong_event_terms
        if negative_terms and (not title_event_terms or (generic_event_only and not vision_terms)):
            reasons[Catalog.EVENT_CAMERA] = tuple(
                [
                    *event_reasons,
                    *(f"negative:{term}:dominant" for term in negative_terms),
                ]
            )
        else:
            catalogs.add(Catalog.EVENT_CAMERA)
            reasons[Catalog.EVENT_CAMERA] = tuple(
                [
                    *event_reasons,
                    *(f"negative:{term}:non_dominant" for term in negative_terms),
                ]
            )
    if snn_terms and vision_terms:
        catalogs.add(Catalog.VISUAL_SNN)
        reasons[Catalog.VISUAL_SNN] = tuple(
            [
                *(f"visual_snn:{term}" for term in snn_terms),
                *(f"vision:{term}" for term in vision_terms),
            ]
        )

    modalities = {"event camera"} if Catalog.EVENT_CAMERA in catalogs else set()
    modalities.update(term for term in vision_terms if term in _VISUAL_MODALITIES)
    tasks = set(vision_terms) - modalities
    return ClassificationResult(
        catalogs=catalogs,
        tasks=tasks,
        modalities=modalities,
        score=len(catalogs),
        reasons=reasons,
    )

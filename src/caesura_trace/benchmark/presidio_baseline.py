"""The optional Presidio comparison, using only installed packages and model."""

from importlib.metadata import version

from caesura_trace.benchmark.models import Span
from caesura_trace.benchmark.runner import System

_MODEL = "en_core_web_lg"
# The email recognizer may fetch a public suffix list. This offline
# comparison uses only the bundled Australian identifier recognizers.
_ENTITY_KINDS = {
    "AU_ABN": "AU_ABN",
    "AU_ACN": "AU_ACN",
    "AU_MEDICARE": "AU_MEDICARE",
    "AU_TFN": "AU_TFN",
}


class BaselineUnavailable(ValueError):
    """An optional dependency or locally installed model is missing."""


def load() -> tuple[System, dict[str, str]]:
    try:
        versions = {
            "presidio": version("presidio-analyzer"),
            "spacy": version("spacy"),
            "model": f"{_MODEL} {version(_MODEL)}",
        }
        import spacy
        from presidio_analyzer import AnalyzerEngine
        from presidio_analyzer.nlp_engine import SpacyNlpEngine
        from presidio_analyzer.predefined_recognizers import (
            AuAbnRecognizer,
            AuAcnRecognizer,
            AuMedicareRecognizer,
            AuTfnRecognizer,
        )

        # Preload the installed package. Presidio's default load can download
        # a missing model, so the analyzer receives an already loaded engine.
        engine = SpacyNlpEngine(models=[{"lang_code": "en", "model_name": _MODEL}])
        engine.nlp = {"en": spacy.load(_MODEL)}
    except (ImportError, OSError):
        raise BaselineUnavailable(
            "Presidio requires the benchmark extra and its installed model"
        ) from None

    analyzer = AnalyzerEngine(nlp_engine=engine, log_decision_process=False)
    for recognizer in (
        AuAbnRecognizer(),
        AuAcnRecognizer(),
        AuMedicareRecognizer(),
        AuTfnRecognizer(),
    ):
        analyzer.registry.add_recognizer(recognizer)
    active = set(analyzer.get_supported_entities("en"))
    enabled = sorted(active & _ENTITY_KINDS.keys())
    ignored = tuple(sorted(active - _ENTITY_KINDS.keys()))
    versions["presidio_recognizers"] = ", ".join(
        sorted(
            r.name
            for r in analyzer.get_recognizers("en")
            if set(r.supported_entities) & set(enabled)
        )
    )

    def detect(text: str) -> tuple[Span, ...]:
        return tuple(
            Span(kind=_ENTITY_KINDS[item.entity_type], start=item.start, end=item.end)
            for item in analyzer.analyze(text=text, language="en", entities=enabled)
        )

    return System(
        tuple(sorted(_ENTITY_KINDS[name] for name in enabled)), detect, ignored
    ), versions

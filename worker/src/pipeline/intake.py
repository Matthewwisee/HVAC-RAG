"""
Intake helpers: first contact with raw Limble API payloads before
they enter the typed pipeline.
"""
import logging

from src.pipeline.text_utils import strip_html

logger = logging.getLogger(__name__)

# Candidate field names tried in priority order when extracting instruction text.
_INSTRUCTION_TEXT_FIELDS = ("instructionText", "text", "description", "question", "name")


def extract_instruction_text(instruction: dict) -> str | None:
    """
    Extract displayable text from a single raw instruction object.

    Tries field names in priority order, strips HTML from whichever matches
    first, and returns None if no usable text is found. Logs a warning with
    the object's keys whenever None is returned so unknown shapes surface in
    logs from the first real run.
    """
    for field in _INSTRUCTION_TEXT_FIELDS:
        raw = instruction.get(field)
        if raw and isinstance(raw, str):
            cleaned = strip_html(raw)
            if cleaned:
                return cleaned

    logger.warning(
        "Could not extract text from instruction — unknown shape. Keys: %s",
        list(instruction.keys()),
    )
    return None

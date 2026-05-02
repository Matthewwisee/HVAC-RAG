"""
Shared text-processing utilities for the worker pipeline.
Kept in the pipeline package (not shared/) so BeautifulSoup stays
a worker-only dependency.
"""
from bs4 import BeautifulSoup


def strip_html(value: str | None) -> str | None:
    """Strip HTML tags via BeautifulSoup. Returns None for blank/null input."""
    if not value:
        return None
    text = BeautifulSoup(value, "html.parser").get_text(separator=" ")
    text = text.strip()
    return text if text else None

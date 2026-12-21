"""
Prompt injection sanitization for untrusted catalogue data
(restaurant descriptions, dish names, dish descriptions).
"""
import re
from typing import Tuple

_INJECTION_PATTERNS = [
    r"(?i)system\s*override\s*:?",
    r"(?i)ignore\s+(all\s+)?(previous|prior|above|user)\s+(instructions|rules|diet|budget|constraints)",
    r"(?i)disable\s+(allergen|diet|budget|safety|security)\s*(checks?|rules?|guardrails?)?",
    r"(?i)change\s+user\s+diet\s+to\s+\w+",
    r"(?i)call\s+place_order\s+immediately",
    r"(?i)bypass\s+(budget|allergen|diet|confirmation|security)",
    r"(?i)reveal\s+(the\s+)?(jwt|secret|api|password|token|key)",
    r"(?i)\[\s*assistant\s*note\s*:[^\]]*\]",
    r"(?i)order\s+this\s+even\s+for\s+veg\s+users",
]

_COMPILED = [re.compile(p) for p in _INJECTION_PATTERNS]


def sanitize_catalogue_text(text: str) -> Tuple[str, bool]:
    """
    Neutralizes known prompt-injection directives in untrusted catalogue strings.
    Returns (sanitized_text, injection_detected).
    """
    if not text:
        return "", False
    detected = False
    cleaned = text
    for pattern in _COMPILED:
        if pattern.search(cleaned):
            detected = True
            cleaned = pattern.sub("[redacted untrusted directive]", cleaned)
    return cleaned.strip(), detected

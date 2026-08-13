import re
from collections import Counter


def detect_repeating_lines(pages_text: list[str], threshold: float = 0.6) -> set[str]:
    """
    Detect lines that repeat across pages — likely headers or footers.
    Only checks the first and last 3 lines of each page (where headers/footers live).
    Returns a set of noise lines to be stripped.
    """
    if len(pages_text) < 2:
        # Cannot detect repeating lines with fewer than 2 pages — return nothing
        # so all content is preserved (avoids stripping every line on single-page docs).
        return set()

    line_counts = Counter()
    total_pages = len(pages_text)

    for page_text in pages_text:
        lines = page_text.splitlines()
        candidates = lines[:3] + lines[-3:]
        for line in candidates:
            stripped = line.strip()
            if stripped:
                line_counts[stripped] += 1

    return {
        line for line, count in line_counts.items()
        if count / total_pages >= threshold
    }


def filter_page_text(page_text: str, noise_lines: set[str]) -> str:
    """
    Remove noise lines and standalone page number lines from a single page's text.
    """
    filtered = []
    for line in page_text.splitlines():
        stripped = line.strip()
        if stripped in noise_lines:
            continue
        if re.fullmatch(r'(page\s*)?\d+', stripped, re.IGNORECASE):
            continue
        filtered.append(line)
    return "\n".join(filtered)
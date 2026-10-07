def detect_language(text: str) -> str:
    """Detect if text contains Cyrillic characters to select 'russian', otherwise 'english'."""
    if not text:
        return "english"
    if any("\u0400" <= c <= "\u04ff" for c in text):
        return "russian"
    return "english"

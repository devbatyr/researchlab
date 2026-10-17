"""2.1-b: split a scraped page into chunks at paragraph and sentence boundaries (replaces RecursiveCharacterTextSplitter(1000, 100)).

The old splitter cut at 1000 characters wherever a separator fell, so the writer got half a sentence, half a table, half a code
line ("is an XLo") and completed it from memory. Here:
  - the unit is a sentence (a line is split at `. ! ?` followed by a capital letter or an opening quote/bracket);
  - a chunk is filled with whole units up to a soft ceiling of CEILING characters; a unit that does not fit starts the next chunk;
  - a table (lines starting with `|`), a list (bullet / numbered lines) and a fenced code block are one unit and never torn;
    a block above BLOCK_MAX characters is split at its line boundaries (a table repeats its header, code is re-fenced);
  - a sentence above HARD_SENTENCE characters is cut at the last space before CEILING (counted in `hard_cut`);
  - no overlap between chunks (the 100-character overlap of the old splitter duplicated text).
Pure functions; the langchain splitter class is built lazily so the module imports without langchain.
"""

from __future__ import annotations

import re
import threading
from typing import Any

CEILING = 1000
HARD_SENTENCE = 2000
BLOCK_MAX = 4000

_FENCE = re.compile(r"^\s*```")
_TABLE = re.compile(r"^\s*\||^.*? \| .*? \| ")  # a row of the markdown form `| a | b |` or of the scraper (`a | b | c`)
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")
_LIST = re.compile(r"^\s*(?:[-*•▶▪–]\s+|\d{1,3}[.)]\s+)\S")
_SENT_END = re.compile(r"(?<=[.!?])[\"')\]»]?\s+(?=[\"'(\[`«#A-ZА-ЯЁ])")
_ABRUPT_OK_END = ".!?:)»\"`|"

_lock = threading.Lock()
_counts = {"chunks": 0, "hard_cut": 0, "blocks_split": 0, "cuts": 0, "cuts_inside_sentence": 0}


def take_counts() -> dict[str, int]:
    """Counters since the last call (the splitter runs in the compression step, the context is built later)."""
    with _lock:
        out = dict(_counts)
        for k in _counts:
            _counts[k] = 0
    return out


def _bump(key: str, n: int = 1) -> None:
    with _lock:
        _counts[key] += n


def _blocks(text: str) -> list[tuple[str, list[str]]]:
    """[(kind, lines)]: kind is code | table | list | text; a text block is one line."""
    lines = text.replace("\r\n", "\n").split("\n")
    out: list[tuple[str, list[str]]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif _FENCE.match(line):
            j = i + 1
            while j < len(lines) and not _FENCE.match(lines[j]):
                j += 1
            out.append(("code", lines[i:j + 1]))
            i = j + 1
        elif _TABLE.match(line):
            j = i
            while j < len(lines) and _TABLE.match(lines[j]):
                j += 1
            out.append(("table", lines[i:j]))
            i = j
        elif _LIST.match(line):
            j = i + 1
            while j < len(lines) and lines[j].strip() and (_LIST.match(lines[j]) or lines[j][:1].isspace()):
                j += 1
            out.append(("list", lines[i:j]))
            i = j
        else:
            out.append(("text", [line]))
            i += 1
    return out


def _cut_long(sentence: str) -> list[str]:
    """A sentence above HARD_SENTENCE: pieces of at most CEILING characters, cut at a space."""
    pieces = []
    rest = sentence
    while len(rest) > CEILING:
        cut = rest.rfind(" ", CEILING // 2, CEILING)
        cut = cut if cut > 0 else CEILING
        pieces.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
        _bump("hard_cut")
    if rest:
        pieces.append(rest)
    return pieces


def _split_block(kind: str, lines: list[str]) -> list[str]:
    """A block above BLOCK_MAX at line boundaries; a table repeats its header, code is re-fenced."""
    head: list[str] = []
    body = lines
    if kind == "table":
        head = lines[:2] if len(lines) > 2 and _TABLE_RULE.match(lines[1]) else lines[:1]
        body = lines[len(head):]
    elif kind == "code":
        head, body = [lines[0]], [l for l in lines[1:] if not _FENCE.match(l)]
    parts, cur = [], []
    size = sum(len(l) + 1 for l in head)
    for line in body:
        if cur and size + len(line) + 1 > BLOCK_MAX:
            parts.append(cur)
            cur, size = [], sum(len(l) + 1 for l in head)
        cur.append(line)
        size += len(line) + 1
    if cur:
        parts.append(cur)
    _bump("blocks_split")
    tail = ["```"] if kind == "code" else []
    return ["\n".join(head + p + tail) for p in parts]


def _units(text: str) -> list[tuple[str, bool]]:
    """[(unit, starts_new_line)]: sentences of text lines, whole blocks of table / list / code."""
    units: list[tuple[str, bool]] = []
    for kind, lines in _blocks(text):
        if kind == "text":
            first = True
            for sentence in _SENT_END.split(lines[0].strip()):
                sentence = sentence.strip()
                if not sentence:
                    continue
                if len(sentence) > HARD_SENTENCE:
                    for piece in _cut_long(sentence):
                        units.append((piece, first))
                        first = False
                else:
                    units.append((sentence, first))
                    first = False
            continue
        block = "\n".join(lines).strip("\n")
        for piece in ([block] if len(block) <= BLOCK_MAX else _split_block(kind, lines)):
            units.append((piece, True))
    return units


def inside_sentence(prev_chunk: str, next_on_same_line: bool) -> bool:
    """R-2.1.2: a cut between two chunks is inside a sentence when the sentence goes on in the page text: the text before the cut does
    not end a sentence, a table row, a list item or a code block, and the text after it is in the same paragraph (the same line:
    the page text has one paragraph per line)."""
    return next_on_same_line and abrupt_end(prev_chunk)


def split_text(text: str, ceiling: int = CEILING) -> list[str]:
    """Chunks of whole sentences / blocks, soft ceiling `ceiling`; a block or sentence above it stands alone."""
    chunks: list[str] = []
    cur = ""
    cuts = inside = 0
    for unit, new_line in _units(text):
        atomic = "\n" in unit
        sep = "" if not cur else ("\n" if new_line else " ")
        if cur and (len(cur) + len(sep) + len(unit) > ceiling or atomic and len(unit) > ceiling):
            chunks.append(cur)
            cuts += 1
            inside += inside_sentence(cur, not new_line)
            cur, sep = "", ""
        cur += sep + unit
    if cur:
        chunks.append(cur)
    _bump("chunks", len(chunks))
    _bump("cuts", cuts)
    _bump("cuts_inside_sentence", inside)
    return chunks


def abrupt_end(body: str) -> bool:
    """True when a chunk ends on neither `. ! ? : ) » " \\` |` nor the end of a table / list / code block."""
    body = body.rstrip()
    if not body:
        return False
    last = body.splitlines()[-1]
    if last[-1:] in _ABRUPT_OK_END or _TABLE.match(last) or _LIST.match(last) or _FENCE.match(last):
        return False
    return True


def make_splitter() -> Any:
    """A langchain TextSplitter (what ContextCompressor's pipeline expects) around split_text."""
    from langchain_text_splitters import TextSplitter

    class SentenceSplitter(TextSplitter):
        def __init__(self) -> None:
            super().__init__(chunk_size=CEILING, chunk_overlap=0)

        def split_text(self, text: str) -> list[str]:
            return split_text(text)

    return SentenceSplitter()

"""Fact Grounding Validator and Report Annotator (Stage 5 / P26, P15, R1-R5, R7, R9, B1-B5).

Extracts verifiable facts (hex addresses, register/bit names, numbers with units)
from research reports, verifies presence against gathered research context,
annotates ungrounded facts in report markdown, and deterministically ensures
the sources section.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union


class FactType(str, Enum):
    HEX = "hex"
    REGISTER_BIT = "register_bit"
    MEASUREMENT = "measurement"


# Common acronyms, architectural terms, and keywords excluded from verification
STOP_WORDS: Set[str] = {
    # Protocols and architectures
    "SPI", "I2C", "DMA", "CPU", "GPIO", "RAM", "ROM", "MSB", "LSB", "API",
    "DPDK", "OVS", "GGUF", "JSON", "YAML", "HTML", "HTTP", "HTTPS", "TCP",
    "UDP", "IP", "LLM", "ARM", "RISC", "RISCV", "CORTEX", "POSIX", "PCI",
    "PCIE", "FIFO", "L1", "L2", "L3", "NUMA", "SIMD", "AVX", "SSE", "SSE2",
    "SSE4", "RTC", "UART", "USART", "CAN", "USB", "MAC", "PHY", "MII", "RMII",
    # Chips and boards
    "STM32", "ESP32", "ESP8266", "STM32F4", "STM32F1", "STM32F7", "STM32H7",
    "ESP32S3", "ESP32C3", "ESP32S2", "ESP32C6", "ESP32H2",
    # Programming primitives
    "UINT32_T", "UINT64_T", "UINT8_T", "UINT16_T", "INT32_T", "INT64_T",
    "INT8_T", "INT16_T", "INT", "CHAR", "VOID", "STRUCT", "STATIC", "RETURN",
    "CONST", "VOLATILE", "INLINE", "IF", "ELSE", "FOR", "WHILE", "NULL",
    "TRUE", "FALSE", "BOOL", "TYPEDEF", "SIZEOF", "EXTERN",
    "YES", "NO", "NONE",
    # Documentation & meta markers
    "NOTE", "IMPORTANT", "WARNING", "TIP", "CAUTION", "TODO", "FIXME",
    "URL", "URI", "MD", "PDF", "DOCX", "CSV", "TSV", "TXT", "RGB", "IEEE",
    # MP-44: performance and hardware jargon the model writes from its own knowledge (compared in upper case)
    "P99", "P50", "CAS", "NIC", "CQE", "SQE", "SPSC", "MPMC", "X86_64", "ARM64", "RFO", "SSD", "NVME", "RAII", "GC",
    # MP-44: header words of table rows (rule B1 takes a single first-column word as an identifier): `| Parameter | ... |`, `| Bit/Field | ... |`
    "PARAMETER", "FIELD",
}

# Mapping of Russian/English engineering units to context search regex patterns
UNIT_REGEX_PATTERNS: Dict[str, str] = {
    # Frequency
    "кгц": r"(?:khz|кГц)",
    "khz": r"(?:khz|кГц)",
    "мгц": r"(?:mhz|МГц)",
    "mhz": r"(?:mhz|МГц)",
    "ггц": r"(?:ghz|ГГц)",
    "ghz": r"(?:ghz|ГГц)",
    "гц": r"(?:hz|Гц)",
    "hz": r"(?:hz|Гц)",
    # Voltage & Current
    "в": r"(?:v|в)",
    "v": r"(?:v|в)",
    "мв": r"(?:mv|мВ)",
    "mv": r"(?:mv|мВ)",
    "кв": r"(?:kv|кВ)",
    "kv": r"(?:kv|кВ)",
    "ма": r"(?:ma|мА)",
    "ma": r"(?:ma|мА)",
    "а": r"(?:a|а)",
    "a": r"(?:a|а)",
    "мка": r"(?:ua|µa|мкА)",
    "ua": r"(?:ua|µa|мкА)",
    "µa": r"(?:ua|µa|мкА)",
    # Time
    "нс": r"(?:ns|нс)",
    "ns": r"(?:ns|нс)",
    "мкс": r"(?:us|µs|мкс)",
    "us": r"(?:us|µs|мкс)",
    "µs": r"(?:us|µs|мкс)",
    "мс": r"(?:ms|мс)",
    "ms": r"(?:ms|мс)",
    "сек": r"(?:s|sec|сек|с)",
    "s": r"(?:s|sec|сек|с)",
    "sec": r"(?:s|sec|сек|с)",
    "с": r"(?:s|sec|сек|с)",
    # Resistance
    "ком": r"(?:kohm|k[ωΩ]|k\s*ohm|ком)",
    "kohm": r"(?:kohm|k[ωΩ]|k\s*ohm|ком)",
    "kω": r"(?:kohm|k[ωΩ]|k\s*ohm|ком)",
    "ом": r"(?:ohm|[ωΩ]|Ом)",
    "ohm": r"(?:ohm|[ωΩ]|Ом)",
    "ω": r"(?:ohm|[ωΩ]|Ом)",
    "мом": r"(?:mohm|m[ωΩ]|мом)",
    "mohm": r"(?:mohm|m[ωΩ]|мом)",
    "mω": r"(?:mohm|m[ωΩ]|мом)",
    # Throughput & Data
    "бит/с": r"(?:bps|bit/s|bits/s|бит/с)",
    "bps": r"(?:bps|bit/s|bits/s|бит/с)",
    "bit/s": r"(?:bps|bit/s|bits/s|бит/с)",
    "кбит/с": r"(?:kbps|kbit/s|kbits/s|кбит/с)",
    "kbps": r"(?:kbps|kbit/s|kbits/s|кбит/с)",
    "kbit/s": r"(?:kbps|kbit/s|kbits/s|кбит/с)",
    "мбит/с": r"(?:mbps|mbit/s|mbits/s|мбит/с)",
    "mbps": r"(?:mbps|mbit/s|mbits/s|мбит/с)",
    "mbit/s": r"(?:mbps|mbit/s|mbits/s|мбит/с)",
    "гбит/с": r"(?:gbps|gbit/s|gbits/s|гбит/с)",
    "gbps": r"(?:gbps|gbit/s|gbits/s|гбит/с)",
    "gbit/s": r"(?:gbps|gbit/s|gbits/s|гбит/с)",
    "б/с": r"(?:b/s|б/с)",
    "b/s": r"(?:b/s|б/с)",
    "кб/с": r"(?:kb/s|кб/с)",
    "kb/s": r"(?:kb/s|кб/с)",
    "мб/с": r"(?:mb/s|мб/с)",
    "mb/s": r"(?:mb/s|мб/с)",
    "гб/с": r"(?:gb/s|гб/с)",
    "gb/s": r"(?:gb/s|гб/с)",
    "кб": r"(?:kb|kbyte|кб)",
    "kb": r"(?:kb|kbyte|кб)",
    "мб": r"(?:mb|mbyte|мб)",
    "mb": r"(?:mb|mbyte|мб)",
    "гб": r"(?:gb|gbyte|гб)",
    "gb": r"(?:gb|gbyte|гб)",
    "байт": r"(?:bytes?|байт(?:ов|а)?)",
    "байта": r"(?:bytes?|байт(?:ов|а)?)",
    "байтов": r"(?:bytes?|байт(?:ов|а)?)",
    "byte": r"(?:bytes?|байт(?:ов|а)?)",
    "bytes": r"(?:bytes?|байт(?:ов|а)?)",
    "бит": r"(?:bits?|бит(?:ов|а)?)",
    "бита": r"(?:bits?|бит(?:ов|а)?)",
    "битов": r"(?:bits?|бит(?:ов|а)?)",
    "bit": r"(?:bits?|бит(?:ов|а)?)",
    "bits": r"(?:bits?|бит(?:ов|а)?)",
    # Countable / Performance (B2, B3)
    "тактов": r"(?:cycles?|тактов|такта|такт)",
    "такта": r"(?:cycles?|тактов|такта|такт)",
    "такт": r"(?:cycles?|тактов|такта|такт)",
    "cycle": r"(?:cycles?|тактов|такта|такт)",
    "cycles": r"(?:cycles?|тактов|такта|такт)",
    "циклов": r"(?:cycles?|цикл(?:ов|а)?)",
    "цикла": r"(?:cycles?|цикл(?:ов|а)?)",
    "цикл": r"(?:cycles?|цикл(?:ов|а)?)",
    "mpps": r"(?:mpps|мpps)",
    "kpps": r"(?:kpps|кpps)",
    "pps": r"pps",
    "mops/s": r"(?:mops/s|мops/s)",
    "kops/s": r"(?:kops/s|кops/s)",
    "ops/s": r"ops/s",
    "cycles/op": r"cycles/op",
    "%": r"%",
}

COUNTABLE_UNITS: Set[str] = {
    "тактов", "такта", "такт", "cycle", "cycles",
    "цикл", "цикла", "циклов",
    "байт", "байта", "байтов", "byte", "bytes",
    "бит", "бита", "битов", "bit", "bits",
}

_FAMILY_CODE = re.compile(r"[A-Z]\d+[A-Z0-9]*")
_HEX_REGEX = re.compile(r"\b0x[0-9a-fA-F]+\b")
_BACKTICK_REGEX = re.compile(r"`([a-zA-Z0-9_]{2,})(?:\([^`]*\))?`")
_UPPERCASE_WORD_REGEX = re.compile(r"\b[A-Z][A-Z0-9_]{1,}[A-Z0-9]\b")
_MEASUREMENT_REGEX = re.compile(
    r"\b((?:\d{1,3}(?:[ \xa0,]\d{3})+|\d+(?:[.,]\d+)?))\s*"
    r"((?:[MМkKкКGГ]?(?:bps|bit/s|bits/s|бит/с|B/s|Б/с|Hz|Гц)|"
    r"[kKкКMМ]?(?:Ohm|[ωΩ]|Ом)|"
    r"[mмkKкК]?(?:V|В)|"
    r"[mмuµмк]?(?:A|А)|"
    r"[kKкКMМGГ](?:B|Б)|(?:bytes?|байт(?:ов|а)?|bits?|бит(?:ов|а)?)|"
    r"ns|нс|us|µs|мкс|ms|мс|s|sec|сек|с|"
    r"[MМkKкК]?pps|[MМkKкК]?ops/s|ops/s|cycles/op|cycles?|цикл(?:ов|а)?|такт(?:ов|а)?)\b|%)",
    re.IGNORECASE,
)
_CJK_FRAG_REGEX = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uac00-\ud7af]+")

CASE_SENSITIVE_ANCHORS: Set[str] = {"CAN"}

CHIP_OR_SYSTEM_ANCHORS: Set[str] = {
    "STM32", "ESP32", "ESP8266", "DPDK", "I2C", "SPI", "UART", "USART",
    "CAN", "USB", "DMA", "GPIO", "RING", "RTE_RING", "MCU", "CR1", "CR2",
}


def count_cjk_fragments(text: str) -> int:
    """Count continuous CJK/Hangul character fragments in text (Rule C2)."""
    if not text:
        return 0
    return len(_CJK_FRAG_REGEX.findall(text))


@dataclass
class GroundingResult:
    total_facts: int
    verified_facts: List[str] = field(default_factory=list)
    ungrounded_facts: List[str] = field(default_factory=list)
    ungrounded_registers_hex: List[str] = field(default_factory=list)
    grounding_rate: float = 1.0
    # MP-40: facts of sentences with citations by class; `mode` is "cited" (checked against the cited sources) or "whole" (the whole context)
    mode: str = "whole"
    grounded_by_cited: List[str] = field(default_factory=list)
    grounded_elsewhere: List[str] = field(default_factory=list)
    uncited_facts: List[str] = field(default_factory=list)
    uncited_numbers: List[str] = field(default_factory=list)
    code_ungrounded: List[str] = field(default_factory=list)


def normalize_unit_str(u: str) -> str:
    """Normalize unit string, transliterating Cyrillic lookalikes in Latin acronyms."""
    u_clean = u.strip()
    if u_clean.upper() in ("В", "V"):
        return "v"
    if u_clean.upper() in ("А", "A"):
        return "a"
    # Replace Cyrillic M, K, G if followed by Latin letters (like bps, bit, hz)
    u_clean = re.sub(r"^[Мм](?=[a-zA-Z])", "m", u_clean)
    u_clean = re.sub(r"^[Кк](?=[a-zA-Z])", "k", u_clean)
    u_clean = re.sub(r"^[Гг](?=[a-zA-Z])", "g", u_clean)
    return u_clean.lower()


def parse_num_and_unit(fact: str) -> Tuple[float, str, str]:
    """Parse number and unit from measurement fact, stripping thousands separators."""
    m = re.match(r"^((?:\d{1,3}(?:[ \xa0,]\d{3})+|\d+(?:[.,]\d+)?))\s*(.*)$", fact.strip())
    if not m:
        return 0.0, fact.strip().lower(), fact.strip()
    num_str, unit_raw = m.group(1), m.group(2)
    num_clean = re.sub(r"[ \xa0]", "", num_str)
    if re.match(r"^\d{1,3}(,\d{3})+$", num_clean):
        num_clean = num_clean.replace(",", "")
    else:
        num_clean = num_clean.replace(",", ".")
    try:
        val = float(num_clean)
    except ValueError:
        val = 0.0
    unit_norm = normalize_unit_str(unit_raw)
    return val, unit_norm, unit_raw


def strip_grounding_annotations(text: str) -> str:
    """Remove previous grounding/truncation warning banners and inline markers idempotently (E4, G5)."""
    # Remove top banners (Russian legacy, English Fact check, Warning: Report truncated)
    cleaned = re.sub(
        r"(?:> ⚠️ \*\*(?:Проверка фактов|Fact check|Проверка качества|Warning[^\*]*)\*\*.*?\n)+(\n*)",
        r"\1",
        text,
    )
    cleaned = re.sub(r"> ⚠️ \*\*(?:Проверка фактов|Fact check|Проверка качества|Warning[^\*]*):\*\*.*?\n\n", "", cleaned, flags=re.DOTALL)
    # Remove inline markers (Russian legacy and English)
    cleaned = re.sub(r"\s*⚠️\[(?:не найдено в источниках|not found in sources|check citation)\]", "", cleaned)
    cleaned = re.sub(r"\s*⚠️\[CJK\]", "", cleaned)
    return cleaned


_TABLE_RULE_LINE = re.compile(r"^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$")


def strip_non_prose(text: str) -> str:
    """MP-44: fenced code blocks (``` ... ```, an unclosed one runs to the end) and table rule rows (`|---|:---:|`) carry no
    claims of the report; their lines are blanked so that nothing is extracted from them."""
    out: List[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            out.append("")
        elif in_fence or _TABLE_RULE_LINE.match(line):
            out.append("")
        else:
            out.append(line)
    return "\n".join(out)


def extract_verifiable_facts_with_context(
    text: str,
) -> List[Tuple[str, FactType, List[str]]]:
    """Extract verifiable facts with nearby line identifiers for proximity verification.

    Returns list of (fact_token, FactType, nearby_line_identifiers).
    """
    cleaned_text = strip_non_prose(strip_grounding_annotations(text))
    seen: Set[str] = set()
    facts: List[Tuple[str, FactType, List[str]]] = []

    def add_fact(token: str, ftype: FactType, nearby_ids: List[str]) -> None:
        cleaned = token.strip()
        if not cleaned or cleaned in seen:
            return
        if cleaned.upper() in STOP_WORDS:
            return
        seen.add(cleaned)
        facts.append((cleaned, ftype, nearby_ids))

    # Line-by-line pass to correlate measurements and hex with nearby identifiers
    lines = cleaned_text.splitlines()
    for line in lines:
        line_ids: List[str] = []
        for m in _BACKTICK_REGEX.finditer(line):
            tok = m.group(1)
            if not tok.isdigit() and tok.upper() not in STOP_WORDS:
                line_ids.append(tok)
        for m in _UPPERCASE_WORD_REGEX.finditer(line):
            tok = m.group(0)
            if len(tok) >= 3 and tok.upper() not in STOP_WORDS:
                line_ids.append(tok)
        for anchor in CHIP_OR_SYSTEM_ANCHORS:
            # MP-44: `CAN` (the bus) is an anchor only in capitals; the English word "can" made `150ms` wait for a neighbour in the context
            flags = 0 if anchor in CASE_SENSITIVE_ANCHORS else re.IGNORECASE
            if re.search(rf"\b{anchor}\b", line, flags) and anchor not in line_ids:
                line_ids.append(anchor)

        # Rule C5: Hex addresses / values in this line
        # Exclude hex shorter than 3 hex digits (e.g. 0x00, 0x1) from verifiable facts
        for m in _HEX_REGEX.finditer(line):
            hex_val = m.group(0)
            if len(hex_val[2:]) >= 3:
                add_fact(hex_val, FactType.HEX, line_ids)

        # Measurements in this line
        for m in _MEASUREMENT_REGEX.finditer(line):
            add_fact(m.group(0), FactType.MEASUREMENT, line_ids)

    # 2. Backtick code identifiers and function names (Rule C4: `func()` -> `func`)
    for m in _BACKTICK_REGEX.finditer(cleaned_text):
        token = m.group(1)
        if not token.isdigit():
            add_fact(token, FactType.REGISTER_BIT, [])

    # 3. Identifiers in markdown table cells (Rule B1)
    for line in lines:
        trimmed = line.strip()
        if trimmed.startswith("|") and trimmed.endswith("|"):
            cells = [c.strip() for c in trimmed.split("|")[1:-1]]
            if not cells or all(c.startswith("-") for c in cells):
                continue
            for i, cell in enumerate(cells):
                for token in re.findall(r"\b[a-zA-Z0-9_]{2,}\b", cell):
                    if token.isdigit() or token.upper() in STOP_WORDS:
                        continue
                    # Rule B1:
                    # - all-caps >= 2
                    is_all_caps = token.isupper() and len(token) >= 2 and any(ch.isalpha() for ch in token)
                    # - uppercase + digit or underscore
                    is_caps_digit_us = any(ch.isupper() for ch in token) and (any(ch.isdigit() for ch in token) or "_" in token)
                    # - single standalone identifier in column 1 (e.g. `|cken|` or `| cken |`)
                    is_single_first = (i == 0 and len(cell.split()) == 1)
                    if is_all_caps or is_caps_digit_us or is_single_first:
                        add_fact(token, FactType.REGISTER_BIT, [])

    # 4. Uppercase identifiers (SPE, CPOL, TXP, DMAR, TXCIE, I2C_CLK)
    for m in _UPPERCASE_WORD_REGEX.finditer(cleaned_text):
        token = m.group(0)
        if len(token) >= 3:
            add_fact(token, FactType.REGISTER_BIT, [])

    return facts


def extract_verifiable_facts(text: str) -> List[Tuple[str, FactType]]:
    """Extract candidate verifiable facts from report markdown (backward compatible)."""
    return [(tok, ftype) for tok, ftype, _ in extract_verifiable_facts_with_context(text)]


def is_fact_in_context(
    fact: str,
    ftype: FactType,
    context_text: str,
    nearby_identifiers: Sequence[str] | None = None,
    require_anchor: bool = True,
) -> bool:
    """Check if fact exists in normalized context text with base unit conversion and proximity.

    require_anchor=False (MP-40, a fact of a cited sentence): the row anchor of rule C5 is not required for a number or hex value;
    the countable-unit rule (B2) still uses the nearby identifiers."""
    if not context_text:
        return False

    def _check_anchor_proximity(spans: List[Tuple[int, int]]) -> bool:
        """Rule C5: require at least one identifier or chip name within ± 200 chars in context."""
        if not require_anchor or not nearby_identifiers:
            return True
        valid_anchors = [a for a in nearby_identifiers if len(a) >= 2]
        if not valid_anchors:
            return True
        for start_pos, end_pos in spans:
            w_start = max(0, start_pos - 200)
            w_end = min(len(context_text), end_pos + 200)
            window = context_text[w_start:w_end]
            for a in valid_anchors:
                if re.search(rf"\b{re.escape(a)}\b", window, re.IGNORECASE):
                    return True
        return False

    if ftype == FactType.HEX:
        hex_clean = fact.lower()
        val_only = hex_clean[2:]
        spans: List[Tuple[int, int]] = []
        for m in re.finditer(rf"\b{re.escape(hex_clean)}\b", context_text, re.IGNORECASE):
            spans.append((m.start(), m.end()))
        if not spans and len(val_only) >= 4:
            for m in re.finditer(rf"\b{re.escape(val_only)}\b", context_text, re.IGNORECASE):
                spans.append((m.start(), m.end()))
        if not spans:
            return False
        return _check_anchor_proximity(spans)

    if ftype == FactType.REGISTER_BIT:
        # MP-44: a whole segment between `_` and the borders: SPE is found in SPI_CR1_SPE (suffix) and SPI_CR1 in SPI_CR1_SPE
        # (prefix), but not in SPEED (the neighbours of a match are not letters or digits)
        pattern = rf"(?<![A-Za-z0-9]){re.escape(fact)}(?![A-Za-z0-9])"
        if re.search(pattern, context_text, re.IGNORECASE):
            return True
        # R-3.1: a family code (F401, F7, H7) is found behind the STM32 prefix: STM32F401xE, STM32F7xx
        if _FAMILY_CODE.fullmatch(fact):
            return bool(re.search(rf"(?<![A-Za-z0-9])STM32{re.escape(fact)}", context_text, re.IGNORECASE))
        return False

    if ftype == FactType.MEASUREMENT:
        val, unit, _ = parse_num_and_unit(fact)
        unit_pat = UNIT_REGEX_PATTERNS.get(unit, re.escape(unit))

        if val.is_integer():
            num_re = rf"(?:{int(val)}|{int(val):,})".replace(",", "[ ,]")
        else:
            num_re = rf"{val:g}".replace(".", "[.,]")

        # 1. Direct regex with pattern
        if unit == "%":
            pat = rf"\b{num_re}\s*%"
        else:
            pat = rf"(?<!\w){num_re}[\s\-]*{unit_pat}(?![a-zA-Z0-9])"

        direct_spans = [(m.start(), m.end()) for m in re.finditer(pat, context_text, re.IGNORECASE)]
        if direct_spans and _check_anchor_proximity(direct_spans):
            return True

        # 2. Countable units rule (B2): proximity to nearby identifier in context
        if unit in COUNTABLE_UNITS and nearby_identifiers:
            num_int_pat = rf"\b{int(val)}\b" if val.is_integer() else rf"\b{val:g}\b"
            for nid in nearby_identifiers:
                if len(nid) < 3:
                    continue
                for m in re.finditer(re.escape(nid), context_text, re.IGNORECASE):
                    w_start = max(0, m.start() - 80)
                    w_end = min(len(context_text), m.end() + 80)
                    if re.search(num_int_pat, context_text[w_start:w_end]):
                        return True

        # 3. Base unit conversions (B2, B3)
        # Frequency
        freq_mult = {
            "гц": 1.0, "hz": 1.0,
            "кгц": 1e3, "khz": 1e3,
            "мгц": 1e6, "mhz": 1e6,
            "ггц": 1e9, "ghz": 1e9,
        }
        if unit in freq_mult:
            hz = val * freq_mult[unit]
            if hz >= 1000:
                s1 = [(m.start(), m.end()) for m in re.finditer(rf"\b{int(hz)}\b", context_text)]
                if s1 and _check_anchor_proximity(s1):
                    return True
                s2 = [(m.start(), m.end()) for m in re.finditer(rf"\b{hz/1e3:g}\s*(?:khz|кГц)\b", context_text, re.IGNORECASE)]
                if s2 and _check_anchor_proximity(s2):
                    return True
            if hz >= 1e6:
                s3 = [(m.start(), m.end()) for m in re.finditer(rf"\b{hz/1e6:g}\s*(?:mhz|МГц)\b", context_text, re.IGNORECASE)]
                if s3 and _check_anchor_proximity(s3):
                    return True

        # Data rate
        rate_mult = {
            "bps": 1.0, "бит/с": 1.0,
            "kbps": 1e3, "кбит/с": 1e3,
            "mbps": 1e6, "мбит/с": 1e6,
            "gbps": 1e9, "гбит/с": 1e9,
        }
        if unit in rate_mult:
            bps = val * rate_mult[unit]
            if bps >= 1000:
                s1 = [(m.start(), m.end()) for m in re.finditer(rf"\b{int(bps)}\b", context_text)]
                if s1 and _check_anchor_proximity(s1):
                    return True
            s2 = [(m.start(), m.end()) for m in re.finditer(rf"\b{bps/1e3:g}\s*(?:kbps|kbit/s|кбит/с)\b", context_text, re.IGNORECASE)]
            if s2 and _check_anchor_proximity(s2):
                return True
            s3 = [(m.start(), m.end()) for m in re.finditer(rf"\b{bps/1e6:g}\s*(?:mbps|mbit/s|мбит/с)\b", context_text, re.IGNORECASE)]
            if s3 and _check_anchor_proximity(s3):
                return True

        # Resistance
        res_mult = {
            "ом": 1.0, "ohm": 1.0, "ω": 1.0,
            "ком": 1e3, "kohm": 1e3, "kω": 1e3,
            "мом": 1e6, "mohm": 1e6,
        }
        if unit in res_mult:
            ohm = val * res_mult[unit]
            if ohm >= 1000:
                s1 = [(m.start(), m.end()) for m in re.finditer(rf"\b{int(ohm)}\b", context_text)]
                if s1 and _check_anchor_proximity(s1):
                    return True
            s2 = [(m.start(), m.end()) for m in re.finditer(rf"\b{ohm/1e3:g}\s*(?:kohm|k[ωΩ]|ком)\b", context_text, re.IGNORECASE)]
            if s2 and _check_anchor_proximity(s2):
                return True
            if unit in ("ком", "kohm", "kω"):
                s3 = [(m.start(), m.end()) for m in re.finditer(rf"\b{val:g}\s*k\b", context_text, re.IGNORECASE)]
                if s3 and _check_anchor_proximity(s3):
                    return True

        return False

    return False


_SOURCE_HEAD = re.compile(
    r"(?m)^[ \t]*(?:\[(\d+)\] )?Source: ([^\n]+?)((?: \| (?:Tier|Type|Version): [^|\n]*)*)[ \t]*\n(?=(?:Title|Content|Section):)"
)
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[`A-ZА-ЯЁ#|])")
_CITE_START = re.compile(r"^\s*(?:\[\d{1,3}\][\s,.;]*)+$")
_FENCE = re.compile(r"^\s*```")


def _norm_url(url: str) -> str:
    return url.strip().rstrip("/")


def source_texts(context: str, source_map: Mapping[int, str]) -> Dict[int, str]:
    """MP-40: n -> the text of all context blocks `[n] Source: <url> | ...` (or `Source: <url>`) of that source. The number comes from the
    source map by URL: the blocks of older traces have no number in the header."""
    by_url: Dict[str, List[str]] = {}
    heads = list(_SOURCE_HEAD.finditer(context))
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(context)
        by_url.setdefault(_norm_url(m.group(2)), []).append(context[m.end():end])
    return {n: "\n".join(by_url[_norm_url(u)]) for n, u in source_map.items() if _norm_url(u) in by_url}


def block_bodies(context: str) -> str:
    """The text of all source blocks without their header lines (a URL in a header is not evidence)."""
    heads = list(_SOURCE_HEAD.finditer(context))
    return "\n".join(context[m.end():(heads[i + 1].start() if i + 1 < len(heads) else len(context))] for i, m in enumerate(heads))


def report_units(text: str) -> List[str]:
    """Sentences and table rows of the report prose (fenced code is left out): the units a citation `[n]` belongs to. A citation that
    opens a sentence (`... text. [3]`) goes back to the sentence before it."""
    units: List[str] = []
    in_fence = False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence or not line.strip():
            continue
        if line.strip().startswith("|"):
            units.append(line)
            continue
        for sentence in _SENT_SPLIT.split(line):
            if _CITE_START.match(sentence) and units:
                units[-1] += " " + sentence.strip()
            elif sentence.strip():
                units.append(sentence)
    return units


def _citing_units(token: str, units: Sequence[str]) -> List[Tuple[str, List[int]]]:
    pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(token)}(?![A-Za-z0-9_])")
    return [(u, extract_citations(u)) for u in units if pat.search(u)]


def code_block_identifiers(text: str) -> List[Tuple[str, List[int]]]:
    """MP-40: upper-case identifiers (registers, macros, bit names) inside fenced code blocks, each with the citations of the nearest
    sentence before the block (the last sentence with a citation of the line that precedes it; empty if none)."""
    out: List[Tuple[str, List[int]]] = []
    seen: Set[str] = set()
    prev_cites: List[int] = []
    prev_line = ""
    in_fence = False
    block_cites: List[int] = []
    for line in text.splitlines():
        if _FENCE.match(line):
            if not in_fence:
                block_cites = prev_cites
            in_fence = not in_fence
            continue
        if in_fence:
            for m in _UPPERCASE_WORD_REGEX.finditer(line):
                tok = m.group(0)
                if len(tok) >= 3 and tok.upper() not in STOP_WORDS and tok not in seen:
                    seen.add(tok)
                    out.append((tok, block_cites))
        elif line.strip():
            prev_line = line
            cites: List[int] = []
            for sentence in report_units(prev_line):
                cites = extract_citations(sentence) or cites
            prev_cites = cites
    return out


def _classify_cited(token: str, ftype: FactType, cited: Sequence[int], texts: Mapping[int, str], whole: str,
                    nearby: Optional[Sequence[str]] = None) -> str:
    """grounded_by_cited | grounded_elsewhere | ungrounded: no row anchor (C5) for a cited fact, the number is looked up in the source."""
    for n in cited:
        text = texts.get(n)
        if text and is_fact_in_context(token, ftype, text, nearby, require_anchor=False):
            return "grounded_by_cited"
    return "grounded_elsewhere" if is_fact_in_context(token, ftype, block_bodies(whole), nearby, require_anchor=False) else "ungrounded"


def verify_grounding(
    report_md: str,
    raw_context: Union[str, Sequence[str], None],
    source_map: Optional[Mapping[int, str]] = None,
) -> GroundingResult:
    """Verify all facts in report markdown against gathered research context.

    With a source map and numbered citations (MP-40) every fact of a sentence or table row that cites `[n]` is looked up in the chunks of
    the cited sources first (grounded_by_cited), then in the whole context (grounded_elsewhere: the citation may be wrong), else it is
    ungrounded; facts of rows without a citation are checked against the whole context as before (uncited_facts). Without a source map,
    without blocks of the mapped sources in the context or without citations in the report: the old check against the whole context.
    """
    if not raw_context:
        ctx_text = ""
    elif isinstance(raw_context, str):
        ctx_text = raw_context
    else:
        ctx_text = "\n\n".join(str(c) for c in raw_context if c)

    facts = extract_verifiable_facts_with_context(report_md)
    prose = strip_non_prose(strip_grounding_annotations(report_md))
    texts = source_texts(ctx_text, source_map) if source_map and ctx_text else {}
    cited_mode = bool(texts) and bool(extract_citations(prose))
    code_ids = code_block_identifiers(strip_grounding_annotations(report_md)) if cited_mode else []

    verified: List[str] = []
    ungrounded: List[str] = []
    ungrounded_reg_hex: List[str] = []
    by_cited: List[str] = []
    elsewhere: List[str] = []
    uncited: List[str] = []
    uncited_numbers: List[str] = []
    units = report_units(prose) if cited_mode else []

    for token, ftype, nearby_ids in facts:
        cited: List[int] = []
        if cited_mode:
            for _, cites in _citing_units(token, units):
                cited += [n for n in cites if n in (source_map or {}) and n not in cited]
        if cited:
            klass = _classify_cited(token, ftype, cited, texts, ctx_text, nearby_ids)
            if klass == "grounded_by_cited":
                by_cited.append(token)
                verified.append(token)
            elif klass == "grounded_elsewhere":
                # a short plain word (RX, CRC) is in every source; a citation check on it is noise, it only counts as found
                if ftype != FactType.REGISTER_BIT or len(token) >= 4 or any(ch.isdigit() or ch == "_" for ch in token):
                    elsewhere.append(token)
                verified.append(token)
            else:
                ungrounded.append(token)
                if ftype in (FactType.HEX, FactType.REGISTER_BIT):
                    ungrounded_reg_hex.append(token)
            continue
        if cited_mode:
            uncited.append(token)
        if is_fact_in_context(token, ftype, ctx_text, nearby_ids):
            verified.append(token)
            if cited_mode and ftype in (FactType.HEX, FactType.MEASUREMENT):
                uncited_numbers.append(token)
        else:
            ungrounded.append(token)
            if ftype in (FactType.HEX, FactType.REGISTER_BIT):
                ungrounded_reg_hex.append(token)

    known = {t for t, _, _ in facts}
    code_missing = []
    for token, cites in code_ids:
        if token in known:
            continue
        sources = [texts[n] for n in cites if n in texts]
        if any(is_fact_in_context(token, FactType.REGISTER_BIT, t, None) for t in sources):
            continue
        if not is_fact_in_context(token, FactType.REGISTER_BIT, ctx_text, None):
            code_missing.append(token)

    total = len(facts)
    if not facts:
        return GroundingResult(total_facts=0, mode="cited" if cited_mode else "whole", code_ungrounded=code_missing)
    rate = len(verified) / total if total > 0 else 1.0

    return GroundingResult(
        total_facts=total,
        verified_facts=verified,
        ungrounded_facts=ungrounded,
        ungrounded_registers_hex=ungrounded_reg_hex,
        grounding_rate=round(rate, 4),
        mode="cited" if cited_mode else "whole",
        grounded_by_cited=by_cited,
        grounded_elsewhere=elsewhere,
        uncited_facts=uncited,
        uncited_numbers=uncited_numbers,
        code_ungrounded=code_missing,
    )


def annotate_report_with_grounding(
    report_md: str,
    ungrounded_facts: Sequence[str],
    cjk_count_after: int = 0,
    is_truncated: bool = False,
    truncation_reasons: Optional[Sequence[str]] = None,
    elsewhere_facts: Sequence[str] = (),
    uncited_numbers: Sequence[str] = (),
    code_ungrounded: Sequence[str] = (),
) -> str:
    """Annotate report markdown with warning markers for ungrounded facts and/or truncation (Rule B4/C4/E4, G5).

    - Inserts top warning banner if truncated and/or ungrounded facts present.
    - Inserts inline `⚠️[not found in sources]` only at FIRST OCCURRENCE of each ungrounded fact.
    - Handles function calls `func()` and bit slices `XX[n:m]` placing marker after bracket.
    """
    clean_md = strip_grounding_annotations(report_md)
    if not (ungrounded_facts or elsewhere_facts or uncited_numbers or code_ungrounded or is_truncated):
        return clean_md

    marker = " ⚠️[not found in sources]"
    # MP-40: a fact found only in sources other than the cited ones gets its own marker; not-found wins when a token is in both lists
    markers: Dict[str, str] = {f: " ⚠️[check citation]" for f in elsewhere_facts}
    markers.update({f: marker for f in ungrounded_facts})
    sorted_facts = sorted(markers, key=len, reverse=True)

    # Separate frontmatter if present
    frontmatter = ""
    body = clean_md
    if clean_md.startswith("---"):
        parts = clean_md.split("---", 2)
        if len(parts) >= 3:
            frontmatter = f"---{parts[1]}---\n\n"
            body = parts[2].lstrip("\n")

    lines = body.split("\n")
    new_lines: List[str] = []
    in_fence = False
    marked: Set[str] = set()

    for line in lines:
        trimmed = line.strip()
        if trimmed.startswith("```"):
            in_fence = not in_fence
            new_lines.append(line)
            continue

        if in_fence or trimmed.startswith("#") or trimmed.startswith(">"):
            new_lines.append(line)
            continue

        cur = line
        for fact in sorted_facts:
            if fact in marked:
                continue

            # 1. Backticks: `fact`, `fact()` or `fact[2:0]` -> marker after closing backtick/bracket (C4)
            pattern_bt = rf"(`{re.escape(fact)}(?:\([^`]*\))?`(?:\[\d+(?::\d+)?\])?)"
            if re.search(pattern_bt, cur):
                cur, n = re.subn(pattern_bt, rf"\1{markers[fact]}", cur, count=1)
                if n > 0:
                    marked.add(fact)
                    continue

            # 2. Standalone word or table cell (avoid URLs or already marked tokens)
            pattern_plain = rf"(?<!`)(?<!\w)(?<!/)({re.escape(fact)}(?:\[\d+(?::\d+)?\])?)(?!`)(?!\w)(?!/)"

            def _repl_plain(m: re.Match[str]) -> str:
                pos = m.start()
                prefix = cur[:pos]
                if "http://" in prefix or "https://" in prefix:
                    last_url = max(prefix.rfind("http://"), prefix.rfind("https://"))
                    after_url = prefix[last_url:]
                    if " " not in after_url and ")" not in after_url:
                        return m.group(0)
                return f"{m.group(0)}{markers[fact]}"

            if re.search(pattern_plain, cur):
                replaced, n = re.subn(pattern_plain, _repl_plain, cur, count=1)
                if replaced != cur:
                    cur = replaced
                    marked.add(fact)

        new_lines.append(cur)

    annotated_body = "\n".join(new_lines)
    banner_lines = []
    if is_truncated:
        banner_lines.append(
            "> ⚠️ **Warning: Report truncated.** Report generation was cut off before completion (missing Conclusion/Summary or incomplete ending)."
        )
    if ungrounded_facts:
        shown = [f"`{f}`" for f in ungrounded_facts[:20]]
        facts_str = ", ".join(shown)
        if len(ungrounded_facts) > 20:
            facts_str += f" (and {len(ungrounded_facts) - 20} more)"
        banner_lines.append(
            f"> ⚠️ **Fact check:** {len(ungrounded_facts)} values not found "
            f"in the collected sources: {facts_str} (marked in text)."
        )

    def _list_banner(items: Sequence[str], text: str) -> None:
        if items:
            shown_items = ", ".join(f"`{f}`" for f in items[:20]) + (f" (and {len(items) - 20} more)" if len(items) > 20 else "")
            banner_lines.append(f"> ⚠️ **Fact check:** {len(items)} {text}: {shown_items}")

    _list_banner(list(dict.fromkeys(elsewhere_facts)), "values found in other sources than cited (check the citation) (marked in text)")
    _list_banner(list(dict.fromkeys(uncited_numbers)), "uncited numbers (no [n] in their sentence; found in the collected sources)")
    _list_banner(list(dict.fromkeys(code_ungrounded)), "code identifiers not found in the cited sources")

    banner = "\n".join(banner_lines) + "\n\n" if banner_lines else ""
    return f"{frontmatter}{banner}{annotated_body}"


# ---- MP-20: numbered sources -----------------------------------------------------------------------------------------
# The core numbers the sources of a run ([1..n], first appearance) and writes the map to trace.json
# (content.source_map). The model cites [n] and writes no reference list; the bot removes whatever list there is
# and builds `## References` from the map.

_SOURCES_TITLE = (
    r"(?:Sources|References|Reference\s+List|Source\s+Documents|Sources\s+and\s+References|"
    r"Bibliography|Источники|Ссылки|Список литературы|Список источников|Список использованных источников)"
    r"(?:\s+\(collected automatically\))?"
)
_SOURCES_HEADING_RE = re.compile(rf"^(#{{1,6}})[ \t]+(?:\d+[.)]\s*)?{_SOURCES_TITLE}[ \t]*:?[ \t]*#*[ \t]*$", re.I)
_SOURCES_BOLD_RE = re.compile(rf"^\*\*[ \t]*(?:\d+[.)]\s*)?{_SOURCES_TITLE}[ \t]*:?[ \t]*\*\*[ \t]*:?[ \t]*$", re.I)
_ANY_HEADING_RE = re.compile(r"^(#{1,6})[ \t]+\S")
_CITATION_RE = re.compile(r"(?<![\w`)\]])((?:\[\d{1,3}(?:[ \t]*,[ \t]*\d{1,3})*\])+)(?!\()")


def count_sources_sections(report_md: str) -> int:
    """Number of sources sections (heading of any level or a bold title line); fenced code is ignored."""
    count, fenced = 0, False
    for line in report_md.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and (_SOURCES_HEADING_RE.match(line.strip()) or _SOURCES_BOLD_RE.match(line.strip())):
            count += 1
    return count


def remove_sources_sections(report_md: str) -> Tuple[str, int]:
    """Remove every sources section the model (or the core) wrote; returns (text, number of removed sections).

    A section runs from its heading to the next heading of the same or a higher level (a bold title counts as level 2)
    or to the end of the document; a `---` rule right before it goes away with it.
    """
    lines = report_md.split("\n")
    kept: List[str] = []
    removed = 0
    fenced = False
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            fenced = not fenced
        m = None if fenced else _SOURCES_HEADING_RE.match(stripped)
        bold = None if fenced else _SOURCES_BOLD_RE.match(stripped)
        if not (m or bold):
            kept.append(line)
            i += 1
            continue
        level = len(m.group(1)) if m else 2
        removed += 1
        while kept and not kept[-1].strip():
            kept.pop()
        if kept and kept[-1].strip() == "---":
            kept.pop()
        i += 1
        inner_fence = False
        while i < len(lines):
            nxt = lines[i]
            if nxt.strip().startswith("```"):
                inner_fence = not inner_fence
            h = None if inner_fence else _ANY_HEADING_RE.match(nxt.strip())
            if h and len(h.group(1)) <= level:
                break
            i += 1
        if i < len(lines):
            kept.append("")
    text = "\n".join(kept).rstrip("\n")
    return (text + "\n" if text else ""), removed


def extract_citations(text: str) -> List[int]:
    """All [n] / [2][5] / [2, 5] citation numbers in order of appearance (duplicates kept).

    Code (fenced and inline), markdown links `[1](url)` and indexing such as `a[1]` are not citations.
    """
    plain = re.sub(r"```.*?(?:```|\Z)", "", text, flags=re.S)
    plain = re.sub(r"`[^`\n]*`", "", plain)
    out: List[int] = []
    for m in _CITATION_RE.finditer(plain):
        out.extend(int(x) for x in re.findall(r"\d+", m.group(1)))
    return out


def analyze_citations(report_md: str, source_map: Mapping[int, str]) -> Dict[str, List[int]]:
    """{'cited': numbers that are in the map, 'invalid': numbers that are not}, both sorted and unique."""
    numbers = set(extract_citations(report_md))
    return {"cited": sorted(n for n in numbers if n in source_map), "invalid": sorted(n for n in numbers if n not in source_map)}


def build_references(source_map: Mapping[int, str], cited: Sequence[int]) -> str:
    """`## References`: the cited sources by number, then `### Other collected sources`."""
    if not source_map:
        return ""
    cited_set = set(cited)
    first = [n for n in sorted(source_map) if n in cited_set]
    other = [n for n in sorted(source_map) if n not in cited_set]
    lines = ["## References", ""]
    lines += [f"- [{n}] {source_map[n]}" for n in first]
    if first:
        lines.append("")
    if other:
        lines += ["### Other collected sources", ""]
        lines += [f"- [{n}] {source_map[n]}" for n in other]
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def parse_source_map(raw: object) -> Dict[int, str]:
    """content.source_map of trace.json ({"1": url, ...}) -> {1: url}; anything else gives {}."""
    if not isinstance(raw, Mapping):
        return {}
    out: Dict[int, str] = {}
    for k, v in raw.items():
        try:
            n = int(k)
        except (TypeError, ValueError):
            continue
        if isinstance(v, str) and v.strip():
            out[n] = v.strip()
    return out


def append_references(report_md: str, source_map: Mapping[int, str]) -> str:
    """Append `## References` built from the map after the (already cleaned) report."""
    refs = build_references(source_map, analyze_citations(report_md, source_map)["cited"])
    if not refs:
        return report_md
    return report_md.rstrip("\n") + "\n\n" + refs


def ensure_sources_section(report_md: str, sources: Sequence[str], source_map: Optional[Mapping[int, str]] = None) -> str:
    """Exactly one sources section at the end.

    With a source map (core 0.3.13+): any section written by the model is removed and `## References` is built from the
    map. Without it (old traces) the old behavior is kept: the model's list stays, a second one is dropped, and an
    automatic list is appended when there is none.
    """
    if source_map:
        cleaned, _ = remove_sources_sections(report_md)
        return append_references(cleaned, source_map)
    return _ensure_sources_section_legacy(report_md, sources)


def _ensure_sources_section_legacy(report_md: str, sources: Sequence[str]) -> str:
    """Ensure report contains a sources section; append deterministic list if missing.

    D3: Matches headings #{1,6} and bold lines matching the title completely.
    If multiple sources sections exist, removes only the second section (preserving text after it).
    E4: Appends '## Sources (collected automatically)' if missing.
    """
    sources_pattern = re.compile(
        r"(?im)^(?:#{1,6}\s+|\*{2}\s*)(?:\d+[\.\)]\s*)?(?:"
        r"Sources|References|Reference\s+List|Source\s+Documents|Sources\s+and\s+References|"
        r"Bibliography|Источники|Ссылки|Список литературы|Список источников|Список использованных источников"
        r")\s*:?\*{0,2}\s*$"
    )
    matches = list(sources_pattern.finditer(report_md))
    if len(matches) > 1:
        m2 = matches[1]
        m2_start = m2.start()
        m2_header = m2.group(0).lstrip()
        if m2_header.startswith("#"):
            m_hash = re.match(r"^#+", m2_header)
            lvl = len(m_hash.group(0)) if m_hash else 2
        else:
            lvl = 2
        rest = report_md[m2.end():]
        next_heading_pat = re.compile(rf"(?m)^#{{1,{lvl}}}\s+")
        next_m = next_heading_pat.search(rest)
        if next_m:
            m2_end = m2.end() + next_m.start()
        else:
            m2_end = len(report_md)

        prefix = report_md[:m2_start].rstrip()
        if prefix.endswith("---"):
            prefix = prefix[:-3].rstrip()
        suffix = report_md[m2_end:].lstrip("\n")
        report_md = prefix + ("\n\n" + suffix if suffix else "\n")

    if sources_pattern.search(report_md):
        return report_md

    if not sources:
        return report_md

    cleaned = report_md.rstrip()
    lines = [cleaned, "", "## Sources (collected automatically)", ""]
    for i, s in enumerate(sources, 1):
        lines.append(f"{i}. {s}")
    lines.append("")
    return "\n".join(lines)

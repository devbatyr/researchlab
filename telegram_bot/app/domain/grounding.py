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
from typing import Dict, List, Sequence, Set, Tuple, Union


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

_HEX_REGEX = re.compile(r"\b0x[0-9a-fA-F]+\b")
_BACKTICK_REGEX = re.compile(r"`([a-zA-Z0-9_]{2,})`")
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


@dataclass
class GroundingResult:
    total_facts: int
    verified_facts: List[str] = field(default_factory=list)
    ungrounded_facts: List[str] = field(default_factory=list)
    ungrounded_registers_hex: List[str] = field(default_factory=list)
    grounding_rate: float = 1.0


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
    """Remove previous grounding warning banner and inline markers idempotently."""
    # Remove top banner
    cleaned = re.sub(r"> ⚠️ \*\*Проверка фактов:\*\*.*?\n\n", "", text, flags=re.DOTALL)
    # Remove inline markers
    cleaned = re.sub(r"\s*⚠️\[не найдено в источниках\]", "", cleaned)
    return cleaned


def extract_verifiable_facts_with_context(
    text: str,
) -> List[Tuple[str, FactType, List[str]]]:
    """Extract verifiable facts with nearby line identifiers for proximity verification.

    Returns list of (fact_token, FactType, nearby_line_identifiers).
    """
    cleaned_text = strip_grounding_annotations(text)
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

    # Line-by-line pass to correlate measurements with nearby identifiers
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

        # Measurements in this line
        for m in _MEASUREMENT_REGEX.finditer(line):
            add_fact(m.group(0), FactType.MEASUREMENT, line_ids)

    # 1. Hex addresses / values
    for m in _HEX_REGEX.finditer(cleaned_text):
        add_fact(m.group(0), FactType.HEX, [])

    # 2. Backtick code identifiers (e.g. `I2C_CLK`, `cken`)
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
) -> bool:
    """Check if fact exists in normalized context text with base unit conversion and proximity."""
    if not context_text:
        return False

    if ftype == FactType.HEX:
        hex_clean = fact.lower()
        if re.search(rf"\b{re.escape(hex_clean)}\b", context_text, re.IGNORECASE):
            return True
        val_only = hex_clean[2:]
        if len(val_only) >= 4 and re.search(rf"\b{re.escape(val_only)}\b", context_text, re.IGNORECASE):
            return True
        return False

    if ftype == FactType.REGISTER_BIT:
        pattern = rf"\b{re.escape(fact)}\b"
        return bool(re.search(pattern, context_text, re.IGNORECASE))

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
        if re.search(pat, context_text, re.IGNORECASE):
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
            if hz >= 1000 and re.search(rf"\b{int(hz)}\b", context_text):
                return True
            if hz >= 1000 and re.search(rf"\b{hz/1e3:g}\s*(?:khz|кГц)\b", context_text, re.IGNORECASE):
                return True
            if hz >= 1e6 and re.search(rf"\b{hz/1e6:g}\s*(?:mhz|МГц)\b", context_text, re.IGNORECASE):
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
            if bps >= 1000 and re.search(rf"\b{int(bps)}\b", context_text):
                return True
            if re.search(rf"\b{bps/1e3:g}\s*(?:kbps|kbit/s|кбит/с)\b", context_text, re.IGNORECASE):
                return True
            if re.search(rf"\b{bps/1e6:g}\s*(?:mbps|mbit/s|мбит/с)\b", context_text, re.IGNORECASE):
                return True

        # Resistance
        res_mult = {
            "ом": 1.0, "ohm": 1.0, "ω": 1.0,
            "ком": 1e3, "kohm": 1e3, "kω": 1e3,
            "мом": 1e6, "mohm": 1e6,
        }
        if unit in res_mult:
            ohm = val * res_mult[unit]
            if ohm >= 1000 and re.search(rf"\b{int(ohm)}\b", context_text):
                return True
            if re.search(rf"\b{ohm/1e3:g}\s*(?:kohm|k[ωΩ]|ком)\b", context_text, re.IGNORECASE):
                return True
            if unit in ("ком", "kohm", "kω") and re.search(rf"\b{val:g}\s*k\b", context_text, re.IGNORECASE):
                return True

        return False

    return False


def verify_grounding(
    report_md: str,
    raw_context: Union[str, Sequence[str], None],
) -> GroundingResult:
    """Verify all facts in report markdown against gathered research context."""
    if not raw_context:
        ctx_text = ""
    elif isinstance(raw_context, str):
        ctx_text = raw_context
    else:
        ctx_text = "\n\n".join(str(c) for c in raw_context if c)

    facts = extract_verifiable_facts_with_context(report_md)
    if not facts:
        return GroundingResult(
            total_facts=0,
            verified_facts=[],
            ungrounded_facts=[],
            ungrounded_registers_hex=[],
            grounding_rate=1.0,
        )

    verified: List[str] = []
    ungrounded: List[str] = []
    ungrounded_reg_hex: List[str] = []

    for token, ftype, nearby_ids in facts:
        if is_fact_in_context(token, ftype, ctx_text, nearby_ids):
            verified.append(token)
        else:
            ungrounded.append(token)
            if ftype in (FactType.HEX, FactType.REGISTER_BIT):
                ungrounded_reg_hex.append(token)

    total = len(facts)
    rate = len(verified) / total if total > 0 else 1.0

    return GroundingResult(
        total_facts=total,
        verified_facts=verified,
        ungrounded_facts=ungrounded,
        ungrounded_registers_hex=ungrounded_reg_hex,
        grounding_rate=round(rate, 4),
    )


def annotate_report_with_grounding(
    report_md: str,
    ungrounded_facts: Sequence[str],
) -> str:
    """Annotate report markdown with warning markers for ungrounded facts (Rule B4).

    - Inserts inline `⚠️[не найдено в источниках]` only at FIRST OCCURRENCE of each fact.
    - Handles bit slices `XX[n:m]` placing marker after bracket: `XX[n:m] ⚠️[...]`.
    - Inserts top warning banner listing up to 20 ungrounded facts.
    """
    clean_md = strip_grounding_annotations(report_md)
    if not ungrounded_facts:
        return clean_md

    marker = " ⚠️[не найдено в источниках]"
    sorted_facts = sorted(set(ungrounded_facts), key=len, reverse=True)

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

            # 1. Backticks: `fact` or `fact[2:0]` -> `fact` marker
            pattern_bt = rf"(`{re.escape(fact)}`(?:\[\d+(?::\d+)?\])?)"
            if re.search(pattern_bt, cur):
                cur, n = re.subn(pattern_bt, rf"\1{marker}", cur, count=1)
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
                return f"{m.group(0)}{marker}"

            if re.search(pattern_plain, cur):
                replaced, n = re.subn(pattern_plain, _repl_plain, cur, count=1)
                if marker in replaced and replaced != cur:
                    cur = replaced
                    marked.add(fact)

        new_lines.append(cur)

    annotated_body = "\n".join(new_lines)
    shown = [f"`{f}`" for f in ungrounded_facts[:20]]
    facts_str = ", ".join(shown)
    if len(ungrounded_facts) > 20:
        facts_str += f" (и ещё {len(ungrounded_facts) - 20})"

    banner = (
        f"> ⚠️ **Проверка фактов:** {len(ungrounded_facts)} значений не найдено "
        f"в собранных источниках: {facts_str} (подробности помечены в тексте).\n\n"
    )

    return f"{frontmatter}{banner}{annotated_body}"


def ensure_sources_section(report_md: str, sources: Sequence[str]) -> str:
    """Ensure report contains a sources section; append deterministic list if missing."""
    if not sources:
        return report_md

    sources_pattern = re.compile(
        r"(?im)^#{1,3}\s+(?:Источники|Ссылки|Список литературы|Список источников|"
        r"Список использованных источников|References|Sources|Bibliography)\b"
    )
    if sources_pattern.search(report_md):
        return report_md

    cleaned = report_md.rstrip()
    lines = [cleaned, "", "## Источники (собраны автоматически)", ""]
    for i, s in enumerate(sources, 1):
        lines.append(f"{i}. {s}")
    lines.append("")
    return "\n".join(lines)

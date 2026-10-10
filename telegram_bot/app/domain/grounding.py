"""Fact Grounding Validator and Report Annotator (Stage 5 / P26, P15, R1-R5, R7, R9).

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
    "ма": r"(?:ma|мА)",
    "ma": r"(?:ma|мА)",
    "а": r"(?:a|а)",
    "a": r"(?:a|а)",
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
    # Resistance
    "ком": r"(?:kohm|k[ωΩ]|k\s*ohm|k\s*omega|кОм)",
    "kohm": r"(?:kohm|k[ωΩ]|k\s*ohm|k\s*omega|кОм)",
    "kω": r"(?:kohm|k[ωΩ]|k\s*ohm|k\s*omega|кОм)",
    "ом": r"(?:ohm|[ωΩ]|Ом)",
    "ohm": r"(?:ohm|[ωΩ]|Ом)",
    "ω": r"(?:ohm|[ωΩ]|Ом)",
    # Throughput & Data
    "мбит/с": r"(?:mbps|mbit/s|mbits/s|мбит/с)",
    "mbps": r"(?:mbps|mbit/s|mbits/s|мбит/с)",
    "кбит/с": r"(?:kbps|kbit/s|kbits/s|кбит/с)",
    "kbps": r"(?:kbps|kbit/s|kbits/s|кбит/с)",
    "гбит/с": r"(?:gbps|gbit/s|gbits/s|гбит/с)",
    "gbps": r"(?:gbps|gbit/s|gbits/s|гбит/с)",
    "кб": r"(?:kb|kbyte|кб)",
    "kb": r"(?:kb|kbyte|кб)",
    "мб": r"(?:mb|mbyte|мб)",
    "mb": r"(?:mb|mbyte|мб)",
    "гб": r"(?:gb|gbyte|гб)",
    "gb": r"(?:gb|gbyte|гб)",
    # Cycles
    "тактов": r"(?:cycles?|тактов|такта)",
    "такта": r"(?:cycles?|тактов|такта)",
    "cycle": r"(?:cycles?|тактов|такта)",
    "cycles": r"(?:cycles?|тактов|такта)",
}

_HEX_REGEX = re.compile(r"\b0x[0-9a-fA-F]+\b")
_BACKTICK_REGEX = re.compile(r"`([a-zA-Z0-9_]{2,})`")
_UPPERCASE_WORD_REGEX = re.compile(r"\b[A-Z][A-Z0-9_]{1,}[A-Z0-9]\b")
_MEASUREMENT_REGEX = re.compile(
    r"\b(\d+(?:[.,]\d+)?)\s*(MHz|кГц|МГц|GHz|ГГц|kHz|Hz|Гц|kbit/s|Mbit/s|Gbit/s|Mbps|Gbps|kbps|"
    r"Мбит/с|Гбит/с|Кбит/с|MB/s|GB/s|KB/s|МБ/с|ГБ/с|КБ/с|ns|нс|us|µs|мкс|ms|мс|сек|"
    r"байт(?:ов|а)?|bytes?|bits?|бит(?:ов|а)?|KB|MB|GB|КБ|МБ|ГБ|кОм|kΩ|kOhm|Ом|Ohm|Ω|"
    r"mV|мВ|mA|мА|V|В|A|А|cycles?|тактов|такта)\b",
    re.IGNORECASE,
)


@dataclass
class GroundingResult:
    total_facts: int
    verified_facts: List[str] = field(default_factory=list)
    ungrounded_facts: List[str] = field(default_factory=list)
    ungrounded_registers_hex: List[str] = field(default_factory=list)
    grounding_rate: float = 1.0


def extract_verifiable_facts(text: str) -> List[Tuple[str, FactType]]:
    """Extract candidate verifiable facts from report markdown.

    Returns a list of (token, FactType) tuples without duplicates,
    preserving order of discovery.
    """
    seen: Set[str] = set()
    facts: List[Tuple[str, FactType]] = []

    def add_fact(token: str, ftype: FactType) -> None:
        cleaned = token.strip()
        if not cleaned or cleaned in seen:
            return
        if cleaned.upper() in STOP_WORDS:
            return
        seen.add(cleaned)
        facts.append((cleaned, ftype))

    # 1. Hex addresses / values
    for m in _HEX_REGEX.finditer(text):
        add_fact(m.group(0), FactType.HEX)

    # 2. Backtick code identifiers (e.g. `I2C_CLK`, `cken`)
    for m in _BACKTICK_REGEX.finditer(text):
        token = m.group(1)
        if not token.isdigit():
            add_fact(token, FactType.REGISTER_BIT)

    # 3. Identifiers in markdown table cells
    for line in text.splitlines():
        trimmed = line.strip()
        if trimmed.startswith("|") and trimmed.endswith("|"):
            cells = [c.strip() for c in trimmed.split("|")[1:-1]]
            for cell in cells:
                for token in re.findall(r"\b[a-zA-Z0-9_]{2,}\b", cell):
                    if not token.isdigit() and token.upper() not in STOP_WORDS:
                        if any(c.isupper() for c in token) or "_" in token or len(token) >= 4:
                            add_fact(token, FactType.REGISTER_BIT)

    # 4. Uppercase identifiers (SPE, CPOL, TXP, DMAR, TXCIE, I2C_CLK)
    for m in _UPPERCASE_WORD_REGEX.finditer(text):
        token = m.group(0)
        if len(token) >= 3:
            add_fact(token, FactType.REGISTER_BIT)

    # 5. Measurements (numbers with engineering units)
    for m in _MEASUREMENT_REGEX.finditer(text):
        add_fact(m.group(0), FactType.MEASUREMENT)

    return facts


def is_fact_in_context(fact: str, ftype: FactType, context_text: str) -> bool:
    """Check if fact exists in normalized context text."""
    if not context_text:
        return False

    if ftype == FactType.HEX:
        # Check both 0xABCD and standalone ABCD if length >= 4
        hex_clean = fact.lower()
        if re.search(rf"\b{re.escape(hex_clean)}\b", context_text, re.IGNORECASE):
            return True
        val_only = hex_clean[2:]
        if len(val_only) >= 4 and re.search(rf"\b{re.escape(val_only)}\b", context_text, re.IGNORECASE):
            return True
        return False

    if ftype == FactType.REGISTER_BIT:
        # Case-insensitive word boundary match
        pattern = rf"\b{re.escape(fact)}\b"
        return bool(re.search(pattern, context_text, re.IGNORECASE))

    if ftype == FactType.MEASUREMENT:
        # Split into number and unit
        m = re.match(r"^(\d+(?:[.,]\d+)?)\s*(.*)$", fact.strip())
        if not m:
            return bool(re.search(rf"\b{re.escape(fact)}\b", context_text, re.IGNORECASE))
        num_raw, unit_raw = m.group(1), m.group(2).lower()
        num_pattern = re.sub(r"[,.]", r"[.,]", num_raw)
        unit_pattern = UNIT_REGEX_PATTERNS.get(unit_raw, re.escape(unit_raw))
        pattern = rf"(?<!\w){num_pattern}[\s\-]*{unit_pattern}(?![a-zA-Z0-9])"
        return bool(re.search(pattern, context_text, re.IGNORECASE))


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

    facts = extract_verifiable_facts(report_md)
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

    for token, ftype in facts:
        if is_fact_in_context(token, ftype, ctx_text):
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
    """Annotate report markdown with warning markers for ungrounded facts.

    - Inserts inline `⚠️[не найдено в источниках]` after ungrounded items.
    - Inserts top warning banner if any ungrounded items exist.
    """
    if not ungrounded_facts:
        return report_md

    marker = " ⚠️[не найдено в источниках]"
    sorted_facts = sorted(set(ungrounded_facts), key=len, reverse=True)

    # Separate frontmatter if already present
    frontmatter = ""
    body = report_md
    if report_md.startswith("---"):
        parts = report_md.split("---", 2)
        if len(parts) >= 3:
            frontmatter = f"---{parts[1]}---\n\n"
            body = parts[2].lstrip("\n")

    lines = body.split("\n")
    new_lines: List[str] = []
    in_fence = False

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
            # 1. Backticks: `fact` -> `fact` marker
            cur = re.sub(
                rf"(`{re.escape(fact)}`)(?! {re.escape(marker)})",
                rf"\1{marker}",
                cur,
            )
            # 2. Standalone word or table cell (avoid URLs or already marked tokens)
            def _repl_plain(m: re.Match[str]) -> str:
                start_pos = m.start()
                prefix = cur[:start_pos]
                if "http://" in prefix or "https://" in prefix:
                    last_url = max(prefix.rfind("http://"), prefix.rfind("https://"))
                    after_url = prefix[last_url:]
                    if " " not in after_url and ")" not in after_url:
                        return m.group(0)
                return f"{m.group(0)}{marker}"

            cur = re.sub(
                rf"(?<!`)(?<!\w)(?<!/)({re.escape(fact)})(?!`)(?! {re.escape(marker)})(?!\w)(?!/)",
                _repl_plain,
                cur,
            )
        new_lines.append(cur)

    annotated_body = "\n".join(new_lines)
    banner = (
        f"> ⚠️ **Проверка фактов:** {len(ungrounded_facts)} значений не найдено "
        "в собранных источниках (подробности помечены в тексте).\n\n"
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

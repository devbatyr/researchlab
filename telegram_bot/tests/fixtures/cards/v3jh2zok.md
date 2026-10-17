---
query: "STM32 hardware SPI controller specification: CR1/CR2 registers, configuration bits and timing diagrams"
profile: "hardware"
tone: "Objective"
language: "english"
report_type: "research_report"
date: "2026-10-17T18:12:16Z"
models:
  smart: "gemma4:12b"
  fast: "qwen3.5:9b"
  strategic: "gemma4:12b"
  embedding: "nomic-embed-text"
sources_count: 20
duration_seconds: 237
grounding:
  rate: 0.9286
  verified_count: 39
  ungrounded_count: 3
  cjk_before: 0
  cjk_after: 0
quality:
  passed: true
  truncated: false
  truncation_reasons: []
  citations: {"cited": [2, 8, 9, 10, 11, 12, 13, 14, 17, 18, 19, 20], "invalid": [], "model_refs_removed": false}
  context: {"sources": 18, "chunks": 47, "primary_share": 0.4451, "tier_share": {"primary": 0.4451, "secondary": 0.1652, "community": 0.3897, "deny": 0.0}, "type_share": {"docs": 0.3798, "source": 0.1168, "mailing-list": 0.0, "forum": 0.2985, "blog": 0.0523, "other": 0.1526}, "deny_chunks": 0, "stale_chunks": 0, "dup_paragraphs": 1, "max_chunks_per_url": 4, "dropped": {"old_versions": 0, "duplicate_chunks": 0, "per_source_limit": 25, "duplicate_paragraphs": 29, "empty_after_dedup": 0, "junk": 3, "weak_limit": 0, "budget": 25}}
  gap_search: {"queries": 2, "tavily_requests": 2, "urls": 8, "new_chunks": 10, "new_primary": 10, "skipped_replay": 0, "facts_added": 8, "seconds": 71.4, "error": null, "query_texts": ["STM32 hardware SPI controller specification CR1/CR2 registers register map", "STM32 hardware SPI controller specification timing diagrams register map"], "gaps": [{"aspect": "CR1/CR2 registers", "reason": "no_primary"}, {"aspect": "timing diagrams", "reason": "no_primary"}]}
  max_prompt_tokens: 18563
  prompt_truncation_risk: false
  llm_retries: 0
  citations_per_1k: 80.92
  uncited_facts: 1
  primary_share: 0.4451
  stale_sources: []
  weak_sources: []
  stale_sources_count: 0
  weak_sources_count: 0
  judge_unsupported: null
  aspects: ["CR1/CR2 registers", "configuration bits", "timing diagrams"]
  coverage_pct: 100.0
  coverage: {"has_section": true, "position": "before_conclusion", "position_before": "before_conclusion", "position_after": "before_conclusion", "matched": {"CR1/CR2 registers": "covered", "configuration bits": "covered", "timing diagrams": "covered"}, "added": [], "extra": [], "unknown_status": [], "overridden": []}
  facts_count: 48
  facts_dropped: {"no_quote_match": 3, "over_limit": 1}
  fact_sheet: {"enabled": true, "sheets": 1, "failed": 0, "errors": [], "seconds": 65.9, "raw_count": 44, "truncated": false, "shown": [48], "quotes_in_prompt": [true]}
---

> ⚠️ **Fact check:** 3 values not found in the collected sources: `30%`, `DS`, `SPIx_DR` (marked in text).
> ⚠️ **Fact check:** 4 values found in other sources than cited (check the citation) (marked in text): `LSBFIRST`, `CPOL`, `CPHA`, `0x0C`

## Summary
The STM32 hardware SPI controller provides a highly configurable interface for serial communication with external devices [2]. It supports various operating modes, including full-duplex synchronous transfers on three lines and simplex synchronous transfers on two lines [17]. The peripheral is controlled via a set of primary and secondary registers (CR1, CR2, SR, etc.) that manage clock polarity, phase, data frame size, and baud rate prescalers [8][9][10]. Advanced features include hardware CRC for reliable communication, multi-master configurations, and software NSS (Slave Select) management [11][12][17].

## Register Map and Architecture
The SPI peripheral utilizes a specific register map for control, status, and data handling [8][9]. The base offsets for these registers are defined as follows:

| Register Name | Offset (Hex) | Size (Bits) | Description |
| :--- | :--- | :--- | :--- |
| SPI_CR1 | 0x00 | 32 | Primary controls (Phase, Polarity, Mode, Frame Size, Enable) [8][9] |
| SPI_CR2 | 0x04 | Various | Secondary SPI parameters [8][9] |
| SPI_SR | 0x08 | Various | Status register (TXR, RXR, RX_CRC, TX_CRC) [8][9] |
| TXR | 0x0C ⚠️[check citation] | - | Register to hold data for transmission [8] |
| RXR | 0x10 | - | Register to hold received data [8] |
| RX_CRC | 0x14 | - | Stores received data CRC (when CRC_EN is active) [8] |
| TX_CRC | 0x18 | - | Stores transmitted data CRC (when CRC_EN is active) [8] |
| SPI_PSCR | 0x20 | 16 | Prescaler value to divide bus clock for SCLK [8] |
| SPI_CRCPR | 0x24 | - | CRC Initial Value & Polynomial [8] |

For the QUADSPI interface, specific registers like the `QUADSPI_DCR` are used to manage high-speed memory parameters [19].

## Configuration Bits
The SPI peripheral's behavior is governed by several configuration bits primarily located in the CR1 and CR2 registers [8][12].

### Operational Modes and Data Handling
*   **Master/Slave Selection:** The `MSTR` bit determines if the peripheral operates in master or slave mode [12].
*   **Data Frame Size:** The `DFF` bit in CR1 determines if the frame is 8-bit or 16-bit [17]. Additionally, the `DS` ⚠️[not found in sources] bits in the `SPIx_DR` ⚠️[not found in sources] register can choose a data frame size from 4-bit up to 16-bit [18].
*   **Bidirectional Mode:** The `BIDIMODE` bit controls 2-line unidirectional mode [12].
*   **RX Only:** The `RXONLY` bit determines if the peripheral is in RX-only mode [12].
*   **LSB/MSB First:** The `LSBFIRST` ⚠️[check citation] bit determines if data is shifted out MSB-first or LSB-first [17].

### Clock and Synchronization
*   **Clock Polarity (CPOL ⚠️[check citation]):** Controls the idle state of the clock [18].
    *   If `CPOL` is reset (0), the SCK pin has a low-level idle state [18].
    *   If `CPOL` is set (1), the SCK pin has a high-level idle state [18].
*   **Clock Phase (CPHA ⚠️[check citation]):** Determines the data sampling edge [18].
    *   If `CPHA` is 0, data is sampled on the leading edge of the clock [18].
    *   If `CPHA` is 1, data is sampled on the trailing edge of the clock [18].
*   **Baud Rate Prescaler:** The baud rate is determined by the APB peripheral clock and the prescaler [10]. For example, a prescaler of 2 is a common default [10]. The communication speed is limited to half of the internal bus frequency [2].

### Hardware Features
*   **CRC Support:** The `CRCEN` bit enables the hardware CRC feature for reliable communication [12][17].
*   **Software NSS (SSM):** The `SSM` bit enables the software NSS mechanism [11]. When set, the `SSI` bit is used to manage the slave select signal manually [11].
*   **Fault Management:** The peripheral supports master mode fault, overrun, and CRC error flags with interrupt capability [17].

## Timing Diagrams and Electrical Characteristics
Timing parameters vary based on the specific MCU and mode (Master vs. Slave) [20].

### Master Mode Characteristics
*   **Maximum Clock Frequency ($f_{SCK}$):** 18 MHz [20].
*   **Rise/Fall Time ($t_{r(SCK)} / t_{f(SCK)}$):** Maximum 8 ns with a capacitive load of $C = 30 \text{ pF}$ [20].

### Slave Mode Characteristics
*   **Clock Duty Cycle ($DuCy(SCK)$):** Between 30% ⚠️[not found in sources] and 70% [20].

### Transaction Intervals (Example)
Specific cycle counts for internal state transitions during a polling transaction were observed in a Nucleo-F303K8 implementation [13]:
*   **Interval 0:** SPI enable to CS low = 6 cycles [13].
*   **Interval 1:** CS low to shift register filled with TX data = 3 cycles [13].
*   **Interval 2:** Shift register filled with TX data to transaction start = 3 cycles [13].
*   **Interval 3:** The actual transaction (e.g., 16 CPU cycles for 8 SPI cycles) [13].

### Other Timing Metrics
*   **USB Transceiver Startup Time:** 1 $\mu$s (guaranteed by design) [20].
*   **QUADSPI Chip-Select High Time (CSHT):** The `CSHT[2:0]` field in the `QUADSPI_DCR` register specifies the minimum number of QSPI_CLK cycles (up to eight) that $nCS$ must remain high [19].

## Coverage
| Aspect | Status | Sources |
| :--- | :--- | :--- |
| CR1/CR2 registers | covered | [8][9][19] |
| configuration bits | covered | [10][11][12][14][17][18] |
| timing diagrams | covered | [13][20] |

## Conclusion
The STM32 SPI controller is a versatile peripheral supporting full-duplex and simplex modes with configurable clock polarity, phase, and data frame sizes. It manages communication through a structured register set (CR1, CR2, SR, etc.) and provides advanced features like hardware CRC and software NSS management. Timing is constrained by the internal bus frequency and specific limits such as an 18 MHz maximum clock in master mode.

## References

- [2] https://www.st.com/content/ccc/resource/training/technical/product_training/group0/52/17/7a/28/2b/90/41/7d/STM32H7-Peripheral-Serial_Peripheral_interface_SPI/files/STM32H7-Peripheral-Serial_Peripheral_interface_SPI.pdf/_jcr_content/translations/en.STM32H7-Peripheral-Serial_Peripheral_interface_SPI.pdf
- [8] https://chromitem-soc.readthedocs.io/en/0.10.0/spi.html
- [9] http://www.learningaboutelectronics.com/Articles/C-structure-code-of-the-SPI-register-map-STM32F407xx.php
- [10] https://community.st.com/stm32-mcus-60/how-is-my-spi-s-baudrate-calculated-using-stm32cubemx-120743
- [11] https://community.st.com/stm32-mcus-embedded-software-32/spi-slave-and-ssi-bit-44980
- [12] https://community.st.com/stm32-mcus-products-25/spi-cr1-bit-spe-will-not-set-142775
- [13] https://community.st.com/stm32-mcus-products-25/spi-timing-117617
- [14] https://community.st.com/stm32-mcus-wireless-35/baud-rate-calculation-for-stm32wle-spi2-in-stm32cubemx-appears-to-be-in-error-4866
- [17] https://deepbluembedded.com/stm32-spi-tutorial
- [18] https://fastbitlab.com/blog/spi-cpol-cpha-discussion
- [19] https://www.st.com/resource/en/application_note/an4760-introduction-to-quadspi-interface-for-stm32-mcus-and-mpus-stmicroelectronics.pdf
- [20] https://www.st.com/resource/en/datasheet/stm32f103c8.pdf

### Other collected sources

- [1] https://wiki.st.com/stm32mcu/wiki/Getting_started_with_SPI
- [3] https://www.st.com/resource/en/application_note/an5050-getting-started-with-octospi-hexadecaspi-and-xspi-interface-on-stm32-mcus-stmicroelectronics.pdf
- [4] https://www.st.com/resource/en/application_note/an5543-guidelines-for-enhanced-spi-communication-on-stm32-mcus-and-mpus-stmicroelectronics.pdf
- [5] https://www.ti.com/lit/pdf/slvae25
- [6] https://www.ti.com/lit/sprugp2
- [7] https://github.com/torvalds/linux/blob/master/drivers/spi/spi-stm32.c
- [15] https://community.st.com/stm32-mcus-wireless-35/spi-changing-cpol-between-transmissions-133254
- [16] https://controllerstech.com/spi-using-registers-in-stm32

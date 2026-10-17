---
query: "PostgreSQL WAL internals: record format, LSN, checkpoints and fsync durability guarantees"
profile: "systems"
tone: "Analytical"
language: "english"
report_type: "research_report"
date: "2026-10-17T18:15:07Z"
models:
  smart: "gemma4:12b"
  fast: "qwen3.5:9b"
  strategic: "gemma4:12b"
  embedding: "nomic-embed-text"
sources_count: 24
duration_seconds: 168
grounding:
  rate: 0.9444
  verified_count: 34
  ungrounded_count: 2
  cjk_before: 0
  cjk_after: 0
quality:
  passed: true
  truncated: false
  truncation_reasons: []
  citations: {"cited": [1, 2, 4, 7, 13, 14, 15, 16, 17, 19, 22], "invalid": [], "model_refs_removed": false}
  context: {"sources": 20, "chunks": 42, "primary_share": 0.5986, "tier_share": {"primary": 0.5986, "secondary": 0.034, "community": 0.3674, "deny": 0.0}, "type_share": {"docs": 0.5259, "source": 0.034, "mailing-list": 0.0, "forum": 0.0, "blog": 0.0233, "other": 0.4169}, "deny_chunks": 0, "stale_chunks": 0, "dup_paragraphs": 2, "max_chunks_per_url": 4, "dropped": {"old_versions": 13, "duplicate_chunks": 0, "per_source_limit": 11, "duplicate_paragraphs": 39, "empty_after_dedup": 0, "junk": 2, "weak_limit": 0, "budget": 47}}
  gap_search: {"queries": 1, "tavily_requests": 1, "urls": 3, "new_chunks": 10, "new_primary": 10, "skipped_replay": 0, "facts_added": 10, "seconds": 10.8, "error": null, "query_texts": ["PostgreSQL WAL internals fsync durability guarantees documentation"], "gaps": [{"aspect": "fsync durability guarantees", "reason": "no_primary"}]}
  max_prompt_tokens: 17376
  prompt_truncation_risk: false
  llm_retries: 0
  citations_per_1k: 67.51
  uncited_facts: 1
  primary_share: 0.5986
  stale_sources: []
  weak_sources: []
  stale_sources_count: 0
  weak_sources_count: 0
  judge_unsupported: null
  aspects: ["record format", "LSN", "checkpoints", "fsync durability guarantees"]
  coverage_pct: 100.0
  coverage: {"has_section": true, "position": "before_conclusion", "position_before": "before_conclusion", "position_after": "before_conclusion", "matched": {"record format": "covered", "LSN": "covered", "checkpoints": "covered", "fsync durability guarantees": "covered"}, "added": [], "extra": [], "unknown_status": [], "overridden": []}
  facts_count: 50
  facts_dropped: {"no_quote_match": 5}
  fact_sheet: {"enabled": true, "sheets": 1, "failed": 0, "errors": [], "seconds": 67.6, "raw_count": 45, "truncated": false, "shown": [50], "quotes_in_prompt": [true]}
---

> ⚠️ **Fact check:** 2 values not found in the collected sources: `XLogRecordBlockImage`, `XLogRecordBlockData` (marked in text).

## Summary
The PostgreSQL Write-Ahead Log (WAL) is a critical subsystem ensuring ACID durability by recording all changes to a sequential log before they are applied to the primary data files [13]. The system utilizes a Log Sequence Number (LSN) as a 64-bit pointer to specific byte offsets within the WAL stream [4][14]. The WAL record format includes structured headers for transaction metadata, resource manager identifiers, and block-specific information, including support for full-page images to mitigate "torn writes" [1][2][22]. Durability is enforced through the `fsync` mechanism, which ensures WAL records are flushed to nonvolatile storage before a transaction commit is confirmed [13]. Checkpoints serve as synchronization points where dirty pages are flushed to disk, and the frequency of these operations is governed by `checkpoint_timeout` and `max_wal_size` [7][19].

## WAL Record Format
PostgreSQL 9.5 introduced a revised WAL format designed to reduce boilerplate and standardize how resource managers record block-specific data [1].

### XLogRecord Structure
The `XLogRecord` struct serves as the primary container for WAL entries. Its size varies based on the system architecture:
*   **Total Size:** 32 bytes on 64-bit systems; 24 bytes on 32-bit systems [1].
*   **Core Fields:**
    *   `xl_tot_len`: Total length of the entire record [1].
    *   `xl_xid`: Transaction ID [1].
    *   `xl_prev`: Pointer to the previous record [1].
    *   `xl_info`: Flag bits for record status [1].
    *   `xl_rmid`: Resource manager ID [1].
    *   `xl_len`: Total length of the resource manager data [1].
    *   `xl_crc`: A CRC-32C (32-bit) check to verify record integrity [1][22].

### Block Headers and Data
Records can contain zero or more `XLogRecordBlockHeader` structures, which provide metadata for specific blocks [1].
*   **Block Reference ID:** Identifies the specific block [1].
*   **Fork Flags:** Indicates if the block is a fork within a relation [1].
*   **Data Length:** The number of payload bytes [1].
*   **Control Flags:**
    *   `BKPBLOCK_HAS_IMAGE` (0x10): Indicates the block data is an `XLogRecordBlockImage` ⚠️[not found in sources] [1].
    *   `BKPBLOCK_HAS_DATA` (0x20): Indicates the block data is an `XLogRecordBlockData` ⚠️[not found in sources] [1].
    *   `BKPBLOCK_WILL_INIT` (0x40): Indicates the redo operation will re-initialize the block [1].
    *   `BKPBLOCK_SAME_REL` (0x80): Indicates the `RelFileNode` is omitted [1].

### Storage Layout
WAL records are written into WAL pages, which are stored in segments (files) of 16 MB [1].

## Log Sequence Number (LSN)
The LSN is the fundamental addressing mechanism for the WAL.

### Technical Specifications
*   **Data Type:** Represented internally as a 64-bit unsigned integer [4][14].
*   **External Representation:** Printed as two hexadecimal numbers (up to 8 digits each) separated by a slash (e.g., `16/B374D848`) [4].
*   **Arithmetic:** LSNs can be subtracted to determine the byte distance between two locations in the WAL [4][14].
*   **Structure (A/B):**
    *   **A:** The higher 4-byte section [17].
    *   **B:** The lower 4-byte section, which can be further decomposed [17].
    *   **Offset:** The lower section typically contains a 3-byte offset into a WAL file. By default, this offset is relative to a 16 MiB file size, though this can vary (e.g., 64 MiB in certain environments like RDS) [17].

## Checkpoints
Checkpoints are the mechanism by which PostgreSQL guarantees that all committed data is persisted to the heap and index files [7].

### Operational Mechanics
*   **Flushing:** At checkpoint time, all "dirty" pages are flushed to disk, and a special checkpoint record is written to the WAL [7].
*   **Scheduling:** Checkpoints occur based on two primary triggers:
    1.  **Time:** Triggered once every `checkpoint_timeout` units of time [19].
    2.  **Volume:** Triggered if the amount of WAL generated reaches the `max_wal_size` limit [19].
*   **WAL Retention:** The server must retain WAL files from the moment of the last completed checkpoint plus the files accumulated during the current checkpoint [19].

### I/O Smoothing
To prevent I/O system saturation, the `checkpoint_completion_target` parameter controls the rate of dirty page flushing. It is expressed as a fraction of the checkpoint interval; a default of 0.9 ensures the checkpoint completes shortly before the next scheduled interval [7].

## Fsync and Durability Guarantees
PostgreSQL employs a "Write-Ahead" strategy where changes are logged to the WAL before being applied to the actual data files [13].

### Durability Mechanisms
*   **Fsync Command:** The `fsync` setting instructs the system to physically flush data from memory to disk during every commit [13].
*   **Commit Guarantee:** When `fsync=on` (the default), PostgreSQL ensures each WAL record is safely written to nonvolatile storage before confirming a transaction commit [13][22].
*   **Integrity Checks:**
    *   **CRC-32C:** Every WAL record is protected by a 32-bit CRC-32C check [22].
    *   **Page Checksums:** Data pages are checksummed by default [22].
    *   **Full Page Images:** To protect against "torn writes" (partial page writes caused by system failures during a 8KB page write), PostgreSQL writes a full page image to the WAL before modifying the page on disk [2][15][22]. These images are always checksum protected [22].

### Risks of Configuration Changes
*   **fsync=off:** Disabling `fsync` allows for faster operations but risks losing committed transactions, corrupting WAL files, and causing the database to fail to start after a crash [13].
*   **Hardware Assumptions:** PostgreSQL assumes the use of RAM with industry-standard Error Correcting Codes (ECC) and does not protect against correctable memory errors [22].

## Parameter Table

| Parameter | Value / Description | Source |
|---|---|---|
| `max_wal_size` | Limit for WAL volume before a forced checkpoint | [19] |
| `checkpoint_timeout` | Time interval for scheduled checkpoints | [19] |
| `checkpoint_completion_target` | Fraction of checkpoint interval (Default: 0.9) | [7] |
| `full_page_writes` | Default: on (Defends against torn writes) | [2][15] |
| `fsync` | Default: on (Guarantees durability on commit) | [13] |
| `wal_sync_method` | Selects method for forcing WAL updates to disk | [16] |
| WAL Segment Size | 16 MB | [1] |
| LSN Size | 64-bit integer | [4][14] |
| XLogRecord Size | 32 bytes (64-bit) / 24 bytes (32-bit) | [1] |
| CRC-32C Check | 32-bit | [22] |

## Gaps in the sources
*   The specific values for `max_wal_size` and `checkpoint_timeout` are not provided in the sources.
*   The specific list of `wal_sync_method` options is not provided.
*   The exact internal logic for the `pg_walfile_name()` function beyond the provided examples is not detailed.
*   The specific "resource managers" supported by the `xl_rmid` field are not listed.

## Coverage
| Aspect | Status | Sources |
|---|---|---|
| record format | covered | [1] |
| LSN | covered | [4][14][17] |
| checkpoints | covered | [7][19] |
| fsync durability guarantees | covered | [13][16][22] |

## Conclusion
PostgreSQL's WAL subsystem provides a robust durability framework by combining structured record logging, 64-bit LSN addressing, and rigorous `fsync` protocols. The transition to the 9.5 format optimized the record structure to 32 bytes (on 64-bit systems) while maintaining essential metadata like CRC-32C integrity checks and resource manager IDs. Durability is fundamentally anchored in the `fsync` operation, which ensures that WAL records—including full-page images to prevent torn writes—are persisted to nonvolatile storage before a commit is acknowledged. Checkpoints manage the synchronization of these logs with the primary data files, with I/O smoothing provided by the `checkpoint_completion_target` to prevent system saturation.

## References

- [1] https://wiki.postgresql.org/images/a/af/FOSDEM-2015-New-WAL-format.pdf
- [2] https://wiki.postgresql.org/wiki/Full_page_writes
- [4] https://www.postgresql.org/docs/current/datatype-pg-lsn.html
- [7] https://www.postgresql.org/docs/current/wal-configuration.html
- [13] https://learnomate.org/sync-durability-postgresql-dba-online-training
- [14] https://pgpedia.info/l/LSN-log-sequence-number.html
- [15] https://pgpedia.info/t/torn-page.html
- [16] https://pgpedia.info/w/wal_sync_method.html
- [17] https://postgres.ai/docs/postgres-howtos/advanced-topics/misc/lsn-values-and-wal-filenames
- [19] https://postgrespro.com/blog/pgsql/5967965
- [22] https://www.postgresql.org/docs/current/wal-reliability.html

### Other collected sources

- [3] https://www.postgresql.org/docs/current/continuous-archiving.html
- [5] https://www.postgresql.org/docs/current/pgwalinspect.html
- [6] https://www.postgresql.org/docs/current/storage-page-layout.html
- [8] https://www.postgresql.org/docs/current/wal-internals.html
- [9] https://www.postgresql.org/docs/release/19.0
- [10] https://github.com/postgres-ai/postgres-howtos/blob/main/0009_lsn_values_and_wal_filenames.md
- [11] https://dev.to/misachi/fun-with-postgres-recovery-f5e
- [12] https://en.wikipedia.org/wiki/PostgreSQL
- [18] https://postgrespro.com/blog/pgsql/5967958
- [20] https://postgresqlco.nf/doc/en/param/wal_sync_method
- [21] https://severalnines.com/blog/point-time-postgresql-database-restoration
- [23] https://www.postgresql.org/docs/current/populate.html
- [24] https://www.postgresql.org/docs/current/monitoring-stats.html

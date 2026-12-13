# Runtime and token efficiency

Compared with `54d32e6` on macOS arm64, CPython 3.13.5, SQLite patch 1.0.0 and PoB2 `3a815eba6c`. Tokens are approximate UTF-8 bytes divided by four, rounded to the nearest token. Savings are relative to the original size or time. Negative savings mean slower calls.

## MCP tool discovery

| Measurement | Bytes | Est. tokens | Saved |
|---|---:|---:|---:|
| Full stdio response¹ | 41,380 → 37,480 | 10,345 → 9,370 | 9.4% |
| Full tool array | 41,335 → 37,435 | 10,334 → 9,359 | 9.4% |
| Core tool array | 19,940 → 18,305 | 4,985 → 4,576 | 8.2% |
| Full array, historical test | 44,890 → 40,957 | 11,223 → 10,239 | 8.8% |
| Core array, historical test | 21,677 → 20,015 | 5,419 → 5,004 | 7.7% |
| SKILL.md | 2,402 → 2,402 | 601 → 601 | 0.0% |

¹ JSON-RPC request ID 2 with the trailing newline. Savings are **3,900 bytes or about 975 tokens per full list**. Client caching determines how often agents pay this cost. The wire array meets the 38 KB target. The historical test uses Python's space-separated, ASCII-escaped `json.dumps`. Even blanking all 61 top-level descriptions would leave 38,600 bytes there with the new parameter guidance. Both profiles match the original exactly after removing only descriptions. The skill retains its workflows.

Largest individual tools in compact bytes include `trade_link` (4,167 → 4,099), `regex` (3,042 → 2,598), `pob_what_if` (1,990 → 1,909), `filter_restyle` (1,368 → 1,324) and `filter_generate` (1,305 → 1,259).

## Calls

CLI figures include the final newline. MCP measures the JSON text inside FastMCP tool results. Every CLI invocation starts a new process. PoB reads use a warm daemon, and MCP uses its own long-lived bridge. Each row omits one warm-up and reports the median of five CLI or three MCP calls.

| CLI | Median ms | Time saved | Bytes | Est. tokens | Bytes saved |
|---|---:|---:|---:|---:|---:|
| --help | 191.444 → 116.116 | 39.3% | 6,248 → 6,248 | 1,562 → 1,562 | 0.0% |
| version | 23.301 → 22.428 | 3.7% | 1,352 → 1,198 | 338 → 300 | 11.4% |
| status | 25.088 → 23.645 | 5.8% | 1,352 → 1,198 | 338 → 300 | 11.4% |
| wiki search | 1,137.829 → 450.346 | 60.4% | 10,273 → 8,042 | 2,568 → 2,011 | 21.7% |
| pob load | 1,324.787 → 1,097.093 | 17.2% | 4,331 → 3,630 | 1,083 → 908 | 16.2% |
| pob audit | 1,965.693 → 32.817 | 98.3% | 21,419 → 14,491 | 5,355 → 3,623 | 32.3% |
| pob supports | 2,143.536 → 27.601 | 98.7% | 13,533 → 10,381 | 3,383 → 2,595 | 23.3% |
| pob tree | 9,168.597 → 222.954 | 97.6% | 8,428 → 5,938 | 2,107 → 1,485 | 29.5% |
| trade search | 444.147 → 411.300 | 7.4% | 3,937 → 3,044 | 984 → 761 | 22.7% |
| trade link | 471.829 → 405.033 | 14.2% | 3,937 → 3,044 | 984 → 761 | 22.7% |
| craft odds, no match | 157.662 → 150.404 | 4.6% | 750 → 632 | 188 → 158 | 15.7% |
| craft odds, priced | 55.692 → 45.423 | 18.4% | 2,184 → 1,777 | 546 → 444 | 18.6% |
| ninja search | 1,619.139 → 827.456 | 48.9% | 67,220 → 45,699 | 16,805 → 11,425 | 32.0% |
| perf | 26.092 → 25.527 | 2.2% | 219 → 182 | 55 → 46 | 16.9% |

| MCP | Median ms | Time saved | Bytes | Est. tokens | Bytes saved |
|---|---:|---:|---:|---:|---:|
| status | 0.644 → 0.574 | 10.9% | 1,197 → 1,197 | 299 → 299 | 0.0% |
| wiki search | 14.984 → 5.685 | 62.1% | 8,041 → 8,041 | 2,010 → 2,010 | 0.0% |
| pob load | 857.256 → 917.962 | -7.1% | 3,558 → 3,558 | 890 → 890 | 0.0% |
| pob audit | 241.250 → 4.323 | 98.2% | 17,557 → 14,490 | 4,389 → 3,623 | 17.5% |
| pob supports | 479.983 → 1.538 | 99.7% | 10,380 → 10,380 | 2,595 → 2,595 | 0.0% |
| pob tree | 1,407.797 → 207.284 | 85.3% | 5,937 → 5,937 | 1,484 → 1,484 | 0.0% |
| trade link | 22.518 → 3.314 | 85.3% | 3,043 → 3,043 | 761 → 761 | 0.0% |
| craft odds, no match | 1.856 → 1.830 | 1.4% | 631 → 631 | 158 → 158 | 0.0% |
| craft odds, priced | 1.561 → 1.210 | 22.5% | 1,776 → 1,776 | 444 → 444 | 0.0% |
| ninja search | 27.719 → 21.846 | 21.2% | 45,698 → 45,698 | 11,425 → 11,425 | 0.0% |

**Repeat reads and first reads differ.** The first CLI audit, supports and tree calls after loading took 1,914 → 942 ms, 2,056 → 1,640 ms and 7,261 → 8,855 ms. Their first MCP calls took 480 → 906 ms, 555 → 1,627 ms and 1,584 → 8,102 ms. In two further MCP trials with a reload before each tree calculation, first reads went from 13,991 → 10,150 ms and 12,448 → 7,298 ms. CPU contention and bridge state varied. These observations do not establish a first-read speedup. A separate eight-repeat MCP load check measured 1,085 → 1,107 ms. Loads still create a fresh build and history entry.

The Lua bridge retains the latest audit, support ranking and passive ranking for identical inputs on the same active build revision. Mutation, slot switches, changed overlays, batch calls and errors invalidate results. CLI audit and supports can reuse the daemon without loading Typer. Distinct builds and parameters still pay calculation costs.

Default CLI JSON drops indentation. Slim audit skips duplicated risk summaries, redundant flag values and full-only defense layers. The full Ice Shot MCP audit remained byte-identical at 24,498 B. Other sampled MCP calls lack a `full` parameter, so they retain all fields. Ninja's 15 build results still cost about 11,425 tokens. Use its existing `limit` for smaller searches. The priced craft returns a 0.014925 hit probability on both revisions.

## Where time went

| Probe | Before ms | After ms | Saved |
|---|---:|---:|---:|
| Help import of cli.common, cumulative | 109.673 | 22.184 | 79.8% |
| Knowledge first search | 858.000 | 139.810 | 83.7% |
| Knowledge warm search | 13.454 | 5.230 | 61.1% |
| FTS5 statement alone | 0.196 | 0.197 | -0.5% |
| Trade bundle first access | 43.280 | 43.200 | 0.2% |
| Mod catalog first access | 191.570 | 90.420 | 52.8% |
| Mod catalog warm | 0.067 | 0.024 | 64.2% |
| Trade stat lookup warm | 10.502 | 1.291 | 87.7% |
| Bridge boot | 2,840.032 | 1,801.124 | 36.6% |
| Bridge ping warm | 0.147 | 0.121 | 17.7% |

- `python -X importtime -m poe2brain.cli --help` no longer imports Pydantic or the locale resolver. Version and status already used a standard-library path. Small differences there and in ping times are noise.
- Warm `Poison` searches issue 37 statements, down from 39. FTS5 retains `VIRTUAL TABLE INDEX 0:M5`. Passive prefixes now use range searches on `idx_entity_names_en` and `idx_passive_nodes_name` in place of scanning a category or the passive table. The existing live gem index replaces two sibling scans. Remaining unindexed name scans use SQLite's ASCII-insensitive LIKE directly. All 34 comparison queries matched, including Chinese and wildcard inputs.
- Knowledge and Ninja skip parsing older or equal local Lua trees. The bundled group slice matched the full Lua parse. Immutable token sets are reused across Trade2 stat matches. The bundle was already cached, with warm reads below 0.001 ms.
- Warm service medians use 20 repetitions for knowledge, stat search and ping, five for the catalog and 100 for the isolated FTS statement. Boot, import and first-access samples are single observations. Local tests ran concurrently during remeasurement.

## Reproduction

From each revision with its own isolated `POE2BRAIN_CACHE_DIR`, bootstrap PoB2 and build the craft core. Run `uv run python benchmarks/measure_efficiency.py` using the same script on both revisions. It prints first and median times, payload bytes and tool array sizes. SQLite plans go to stderr. Temporary home and cache path lengths affect version, status, load and perf bytes.

The fixture is `tests/fixtures/iceshot_code.txt`, with `Poison` for knowledge, `life` for trade stats, `ms_boots` plus `life:65` for offline Trade2, and `tests/fixtures/sample_builds.json.gz` for Forbidden Rites. The separate priced case uses `POE2BRAIN_PRICE_SNAPSHOT=tests/fixtures/price_snapshot.json poe2 craft odds --base "Attuned Wand" --lever "Greater Exalted Orb" --target MoreSpellDamageOnWeapon8 --offline-prices --json`. The MCP equivalent passes the same target as a list. Price age varies by run.

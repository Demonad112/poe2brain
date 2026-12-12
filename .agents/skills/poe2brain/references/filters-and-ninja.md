# `poe.ninja` & Loot Filter Studio

- **`poe.ninja` (`poe2_ninja_*`):** Strictly respects HC/SSF (never falls back to SC Trade). Keep `audit=False` in bulk; set `audit=True` only for full Pinnacle audits, `probe_timeline=True` for budget stepping stones, and `load_into_pob=True` to persist into a PoB2 slot. If `notes` starts with `export_missing_main_skill`, the poe.ninja export dropped the damage skills: do not report its PoB2 DPS; explain the archetype with `poe2_explain_mechanic` and ask for the owner's PoB code.
- Use `poe2_pob_compare(peers=[...])` or `peer_filter={"skill":"Spark"}` (`poe2 pob compare --peers CODE --peers URL` or `--peers '{"skill":"Spark"}'`) to test the five most common missing choices on `slot_b`. Incomplete exports are skipped.
- **Loot Filters (`poe2_filter_*`, `poe2 filter --help`):** Default to `poe2_filter_restyle` writing to a separate output path (never overwrite the source). Use `generate` only from scratch, `heal` for legacy filters, `validate` for external files, and `simulate` to check rule cascades.
- **Install:** Write to the live filter folder only on explicit user request; on CN realm ask for the in-game filter folder, never `WeGameFilters`.

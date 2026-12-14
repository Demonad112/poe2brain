# Loot filters

Use `poe2_filter_presets` to choose a starting point. Prefer `poe2_filter_restyle` for existing filters. Write to a separate output path and preserve the original. Use `poe2_filter_generate` to start from scratch and `poe2_filter_heal` for legacy syntax.

For live tiers try `poe2_filter_restyle(source="strict", pob="archetype:poison_pathfinder", base_only=false, out_path="upgrades.filter")`. Check `validation`, `price_source` and `base_samples`. Unique highlights identify possible drops by base.

Validate external files with `poe2_filter_validate`. Use `poe2 filter simulate` to check rule order. Install only on explicit request. On cn ask for the in-game filter folder and avoid `WeGameFilters`.

# Trade and economy

- Parse clipboard text with `poe2_parse_item`. Use `poe2_price_check` for roll-sensitive items or `poe2_triage_dump` for batches. With a build pass the slot for measured deltas. Prefer `recommended_market_value_exalted` or `securable_median_exalted` when fixer warnings appear.
- Quote via `poe2_currency_price`. Exalted = 1.0. Keep missing quotes null. Include league, source, `fetched_at` and `data_age_seconds`. Report Gold separately. Use `history=true` for a time series and `poe2_market_scan` for movers or replay. Check `poe2_status(rate_limits=true)` before large batches.
- Use `poe2_farming_strategy`, `poe2_boss_ev` and `poe2_scan_arbitrage` for farming, entry costs and exchange spreads. Check stock on each leg and report Gold efficiency. Distinguish expected returns from guaranteed proceeds.

## Shopping under a cap

Use direct `poe2_trade_link` with `list_presets` or `search_stats` first. A cap such as `50ex` includes equivalent currencies. Use `2d` to restrict asks to Divine. Pass mandatory floors in `stats`, alternatives in `any_stats` with `min_any_match`, and preferences in `weighted_stats`. Use `corrupted="any"` for both states. Check augment sockets separately from rune sockets.

Open `prefilled_url` for the exact weighted search. Public results may be sampled by a leading stat. Report sample size and distinct sellers. Compare `pareto_optimal` and `best_value` within the sample. Use `poe2_find_upgrades` for measured PoB2 gain and effective cost, including expected finishing costs when requested.

## Multi-Slot Budget Plans

Use `poe2_plan_upgrades` to compare `budgets` against one offer set. Reuse the same `listing_id` for dual-slot rings. For cn, ask for prices and pass player-supplied offers such as

```json
[{"slot":"Boots","listing_id":"my-boots-1","price_exalted":12,"item_text":"Rarity: RARE\nWind Stride\nStraw Sandals\nImplicits: 0\n25% increased Movement Speed\n+35% to Fire Resistance"}]
```

For owned items omit `price_exalted`. Custom `floors` replace resistance and EHP non-regression. Report `floor_checks`, rejection counts and defensive losses. Refresh the winning asks before buying.

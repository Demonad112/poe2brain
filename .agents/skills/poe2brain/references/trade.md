# Trade and economy

For offline swaps, use `poe2_parse_item(item_text=..., slot="main")` in the trade module or
`poe2 trade import-text --file offers.txt --slot main --json` with a loaded local build.
Keep each Copy Item rarity header and append its optional price (`~price 2 divine` or
`一口价：15 崇高石`). Report DPS rank, EHP change and warnings. A null price is unknown.

- Parse clipboard text with `poe2_parse_item`. Use `poe2_price_check` for roll-sensitive items or `poe2_triage_dump` for batches. With a build pass the slot for measured deltas. Prefer `recommended_market_value_exalted` or `securable_median_exalted` when fixer warnings appear.
- Quote via `poe2_currency_price`. Exalted = 1.0. Keep missing quotes null. Include league, source, `fetched_at` and `data_age_seconds`. Report Gold separately. Use `history=true` for a time series and `poe2_market_scan` for movers or replay. Check `poe2_status(rate_limits=true)` before large batches.
- Use `poe2_farming_strategy`, `poe2_boss_ev` and `poe2_scan_arbitrage` for farming, entry costs and exchange spreads. Check stock on each leg and report Gold efficiency. Distinguish expected returns from guaranteed proceeds.

## Shopping links and shared IP limits

Prepare links offline when the player just needs searches. For several slots use
`poe2 trade link -c bow -c boots --max-price 2ex --offline --open` or
`poe2_trade_link(category=["bow","boots"], max_price="2ex", live=false, open_browser=true)`.
Omit opening unless requested. Multi-slot searches default to offline unless sampling
or live verification is requested. The browser still spends quota. Use the built-in
opener to space distinct tabs three seconds apart, including when opening different
filters via `poe2brain.trade.link_builder.open_trade_links(urls)`. Never burst parallel tabs.

For prices or measured gains, reuse one live sample. Check `poe2_status(rate_limits=true)`
before another search. On a rate limit, wait the reported interval before opening links
or retrying. Preparing a `?q=` link needs no server request. It confirms no price or stock.

## Shopping under a cap

Use direct `poe2_trade_link` with `list_presets` or `search_stats` first. A cap such as `50ex` includes equivalent currencies. Use `2d` to restrict asks to Divine. Pass mandatory floors in `stats`, alternatives in `any_stats` with `min_any_match`, and preferences in `weighted_stats`. Use `corrupted="any"` for both states. Check augment sockets separately from rune sockets.

For capped upgrades, sample bow pDPS, other attack DPS or the leading PoB stat before measuring gains. Override with `--sort ev_desc` for evasion, or `--sort price_asc` for cheapest-first. Open `prefilled_url` for the exact weighted search. Public results may be sampled by a leading stat. Report sample size and distinct sellers. Compare `pareto_optimal` and `best_value` within the sample. Use `poe2_find_upgrades` for measured PoB2 gain and effective cost, including expected finishing costs when requested.

## Multi-Slot Budget Plans

Use `poe2_plan_upgrades` to compare `budgets` against one offer set. Reuse the same `listing_id` for dual-slot rings. For cn, ask for prices and pass player-supplied offers such as

```json
[{"slot":"Boots","listing_id":"my-boots-1","price_exalted":12,"item_text":"Rarity: RARE\nWind Stride\nStraw Sandals\nImplicits: 0\n25% increased Movement Speed\n+35% to Fire Resistance"}]
```

For owned items omit `price_exalted`. Custom `floors` replace resistance and EHP non-regression. Report `floor_checks`, rejection counts and defensive losses. Refresh the winning asks before buying.

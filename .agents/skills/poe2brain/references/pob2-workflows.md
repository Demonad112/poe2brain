# Headless PoB2 workflows

Use `poe2_pob_*` or `poe2 pob` for DPS, EHP, Spirit, resistances, passive paths and swap results. Keep uncalculated values null.

- Use `poe2 lang ja` (or `ru`, `ko`) for entity names only in `names_i18n`. Prose stays in English.
- Plan with `poe2_status(plan_for="Upgrade my boots for 30 ex")` or `poe2 plan "Upgrade my boots for 30 ex"`. Supply each step's `missing_inputs` before calling its tool.
- Use `poe2_search_knowledge(query="Spirit", source="wiki")` or `poe2 wiki community Spirit` for a community extract cached for one hour. Cite its URL and revision separately from synced GGG data.
- Compare pasted EN/ZH guide names with `poe2_pob_compare(guide_text="Use Ice Shot", slot_a="main")` or `poe2 pob compare --guide-text guide.txt`. Check confidence and review `ambiguous_lines` separately.

## Load a build

- Use `poe2 campaign route --act 1` or `poe2_search_knowledge(campaign=True, act=1)`. For progress use `poe2 campaign status --client-log PATH --class Ranger` or pasted `client_log` and `class_name`. Unseen reward zones are possible misses only.
- Run `poe2 overlay --client-log PATH --slot main` for the local Tk companion with milestones from `poe2_pob_export(fmt="ggg_build_pack")`.
- Open the local workbench with `poe2 web --open`. The opt-in BYO-key assistant sends questions and build context to your provider.
- Save versioned guides with `poe2 guide save Spark` and compare revisions with `poe2 guide diff Spark --rev 1 --rev 2`.
- Sync slots, checkpoints and guides with `poe2 pob slots sync --to DIR` or `--from DIR` using a shared folder or local Git checkout.

Keep the player in `main`, the guide in `ref` and experiments in `candidate`. Use `poe2_pob_what_if` for previews and `poe2_pob_undo` or `poe2_pob_redo` for per-slot history.

- Check `poe2 version --json` for PoB2 `9ad086b4` with trap crafting, unique shield skills and Nightguard. Local patches apply Umbral Well's 1.0 effects and preserve all six charms through GGG export and reimport.
- Load share codes, XML, GGG builds and supported guide URLs with `poe2 pob load`. Offline GGG/PoE2DB passive tree URL imports preserve Warband choices for `Lessons in War`. Legacy `0_5` share codes support read-only migration.
- For off-ladder 404s use `import_local` or `import_character`. On `BrowserVerificationRequired`, show `browser_url` and wait for pasted output. Request a full export if `unresolved_equipment_slots` is non-empty.
- Search official changes with `poe2_search_knowledge("Freezing Trap", patch_feed=True, since="2026-12-10")` or `poe2 wiki patches --since 2026-12-10 "Freezing Trap" --json`. Cite dates and GGG links independently of engine freshness.
- Resolve local changes with `poe2 pob import-local --reload source` or `--reload keep`. Use `poe2 pob slots checkpoint` to save, diff or restore and `slots spec` or `slots itemset` to list, select or copy variants.

## Audit before changing gear

1. Use `poe2_pob_audit(full=True)` or `poe2 pob audit --full --json`. Pass `skill_group` when known. Compare `raw_stats` and `sustainable_pinnacle_stats`. Report major `stripped_flags`, `patchOverlay`, `unmodeled_mechanics`, `import_warnings`, unselected quest rewards, Vaal limb risks and negative Life Regen.
2. Read `defense_layers` to separate Avoidance (evade and block), Mitigation (resistances and Max Hits) and Recovery (regen, ES recharge and active charms). Look for resistance inversion combined with ignored resistances, Oracle `Forced Outcome` and Duelist or Shadow red text. Check Stealth, Valour, Stance, Traps, Runic Ward and Shadowcloak against `poe2_explain_mechanic` and the audit.
3. For Hardcore, pass pasted `Client.txt` text to `poe2_pob_hc_audit(client_log=..., death_recap=...)` or run `poe2 pob hc-audit --client-log PATH --death-recap TEXT --json`. The CLI reads the file once. Check `session_summary` for elapsed time, zones and deaths. Optional Death Recap text adds details to the latest death and recommendations in `death_recap_analysis`.
4. Review `spirit_reservations` and each weapon set pool. Run `poe2 pob spirit --weapon-set 3 --json` for Weapon Set 3. A null budget or `N/A` means PoB2 did not calculate that pool.
5. Check sustainable hits with `poe2 pob boss-check Xesht` and tier-specific Waystone rolls with `poe2 pob map-check --tier 15`. Leave unverified damage and survival estimates null.

## Find passives and plan upgrades

- Use `poe2_explain_mechanic` for PoE2 1.0.0.2 (118 cards, 0 conflicts). Coverage includes all keystones, Warband choices and Conquerors factions, castles and troops.
- Check a support by exact name or ID with `poe2_pob_supports(check_support="Rapid Attacks I")` or `poe2 pob supports --check-support "Rapid Attacks I" --json`. Read `support_check.status` and `failed_requirement` for incompatibilities.
- Set a sustainable stack count before ranking supports that change stack limits. Escalating Poison can show a negative single-stack PoB2 delta because it shortens each poison while allowing an extra stack.
- Call `poe2_pob_tree(class_region="Ranger", reachable_within=3)` or `poe2 pob tree --class-region Ranger --reachable-within 3 --json`. This lists unallocated passives in the Ranger Voronoi region within three steps of the active allocation. Use `top_n` or `--top` to control the list size.
- Supply a returned ID or exact name as `path_to` or `--path-to`. Use IDs for duplicate names. Read `path_node_ids` in allocation order and `point_cost` for the cost. Without a distance filter, an owned node returns an empty path and zero cost, and an unreachable node returns null for both. Use `--mode steiner --targets` for multiple targets.
- Try `fix_gaps`, `optimize_runes`, `spirit` and `tree` before `stat_weights`, `find_upgrades` or `plan_upgrades`. Check synced rules for Forgemarks, Bloodmarks and Potent Liquid Contempt before pricing a craft.
- Preview passive swaps with `poe2 pob respec --points 4`, links with `poe2 pob supports --optimize --sockets 3` or both with `poe2 pob optimize --goal dps`.
- Preview EN or zh-CN item text with `poe2_pob_eval_item` or `poe2 pob eval-item`. Slots include `Charm 4` through `Charm 6` and `Weapon 1 Set 3`. Report Item Fit (`item_fit.verdict`, `primary_driver`, mod tiers and roll ranges) alongside DPS, EHP and Spirit changes. Rank live uniques for a slot with `rank_uniques_slot` (`--rank-uniques "Ring 1"`), and find the minimum roll for a target with `poe2_pob_what_if(solve_for=..., target=...)` (`--solve-for '+#% to Fire Resistance' --target FireResist=75`).
- Compare guide coverage with `poe2_pob_compare(target_checklist=True)` (`--target-checklist`). Check changes with `verify` or `ablate`. For Day 0 (`blind=True`), keep `Power_SC`, `Adoption_SC`, `Adoption_HC` and `Adoption_HCSSF` separate.
- Save combat settings with `poe2_pob_what_if(preset_save="boss")`, list with `preset_list=True`, preview with `preset_apply="boss"` and persist with `apply=True` (`poe2 pob preset save|list|preview|apply`).
- Use `poe2_pob_export(fmt="leveling_order")` or `poe2 pob export --format leveling_order` for connected PoB gains per point by band, quest and trial rewards, and gear/gem level requirements.
- Export five leveling milestones with `poe2_pob_export(fmt="ggg_build_pack")` (`--format ggg_build_pack`). Use `poe2_pob_export(fmt="learning_html")` or `poe2 pob export --format learning_html --out guide.html` for a self-contained interactive guide to skills, gear, defenses and leveling.

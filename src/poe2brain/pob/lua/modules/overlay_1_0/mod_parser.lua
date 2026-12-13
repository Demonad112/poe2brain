-- SPDX-License-Identifier: GPL-3.0-only
-- Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
-- Extend mod parsing and combat options, then synchronize loaded and future trees.

return function(ctx, core, parseOverlay10ModLine)
	local common = ctx.common
	local normKey = core.normKey
	local makeMod = core.makeMod
	local isPatch10OverlayActive = core.isPatch10OverlayActive
	local origParseMod = core.origParseMod

	do
		if type(modLib) == "table" and type(origParseMod) == "function" then
			modLib.parseMod = function(line, isComb)
				-- Native 1.0 ModRunes adds "Other" to the Fox Idol line, but ModParser omits it.
				if line == "Other Idols socketed in this item gain the benefits of their Bonded modifiers" then
					return { makeMod("SocketedIdolsUseBondedModifiers", "FLAG", true, 0, 0) }, nil
				end
				if isPatch10OverlayActive(ctx.build) then
					local customList = parseOverlay10ModLine(line)
					if customList then
						return copyTable(customList), nil
					end
				end
				return origParseMod(line, isComb)
			end
		end
	end

	-- 1.0 combat-state config options not yet present in upstream PoB2 v0.25.0 ConfigOptions.lua.
	local OVERLAY_1_0_CONFIG_OPTIONS = {
		{ var = "conditionAmbushingSkill", type = "check", label = "Are you using an Ambushing Skill?", cond = "AmbushingSkill" },
		{ var = "conditionParrying", type = "check", label = "Are you Parrying?", cond = "Parrying" },
	}
	local OVERLAY_1_0_NEW_CONFIG_OPTIONS = {}
	do
		local metaMap = ctx.configMetaByVar or {}
		for _, opt in ipairs(OVERLAY_1_0_CONFIG_OPTIONS) do
			if not metaMap[opt.var] then
				metaMap[opt.var] = {
					var = opt.var,
					section = "1.0 Combat State",
					type = opt.type,
					label = opt.label,
				}
				OVERLAY_1_0_NEW_CONFIG_OPTIONS[#OVERLAY_1_0_NEW_CONFIG_OPTIONS + 1] = opt
			end
		end
		local cfgTabCls = common.classes.ConfigTab
		if type(cfgTabCls) == "table" and type(cfgTabCls.BuildModList) == "function" and #OVERLAY_1_0_NEW_CONFIG_OPTIONS > 0 then
			local origCfgBuildModList = cfgTabCls.BuildModList
			function cfgTabCls:BuildModList(...)
				local res = origCfgBuildModList(self, ...)
				if isPatch10OverlayActive(self.build) and self.modList then
					local activeSet = self.configSets and self.configSets[self.activeConfigSetId]
					local input = (activeSet and activeSet.input) or self.input or {}
					for _, opt in ipairs(OVERLAY_1_0_NEW_CONFIG_OPTIONS) do
						local val = input[opt.var]
						if opt.type == "check" and val then
							self.modList:NewMod("Condition:" .. opt.cond, "FLAG", true, "Config", { type = "Condition", var = "Combat" })
							if opt.cond == "UsingLifeFlask" or opt.cond == "UsingManaFlask" then
								self.modList:NewMod("Condition:UsingFlask", "FLAG", true, "Config", { type = "Condition", var = "Combat" })
							end
						elseif opt.type == "count" and type(val) == "number" and val > 0 then
							self.modList:NewMod("Multiplier:" .. opt.mult, "BASE", val, "Config", { type = "Condition", var = "Combat" })
						end
					end
				end
				return res
			end
		end
	end

	-- Re-process already-loaded 1_0 PassiveTree nodes (boot-order sync + clean ON/OFF A/B round-trip)
	-- and guarantee Sinister Jewel Socket flags + non-nil node.stats on every loaded tree.
	local trackedOverlayTreeNodes = setmetatable({}, { __mode = "k" })

	local function nodeLooksSinister(node)
		if type(node) ~= "table" or not node.isJewelSocket then
			return false
		end
		if node.sinister then
			return true
		end
		local dnLow = normKey(node.dn or node.name or "")
		if dnLow == "sinister jewel socket" then
			return true
		end
		for _, line in ipairs(node.sd or node.stats or {}) do
			if normKey(line) == "sinister jewel socket" then
				return true
			end
		end
		return false
	end

	local function nodeHasOverlay10Lines(node)
		if type(node) ~= "table" or type(node.sd) ~= "table" or #node.sd == 0 then
			return false
		end
		for i, line in ipairs(node.sd) do
			if parseOverlay10ModLine(line) ~= nil then
				return true
			end
			if node.sd[i + 1] then
				local comb = tostring(line) .. " " .. tostring(node.sd[i + 1])
				if parseOverlay10ModLine(comb) ~= nil then
					return true
				end
			end
		end
		return false
	end

	local function syncTree10Nodes(tree, activeSpec)
		if type(tree) ~= "table" or type(tree.nodes) ~= "table" or type(tree.ProcessStats) ~= "function" then
			return
		end
		local tracked = trackedOverlayTreeNodes[tree]
		if not tracked then
			tracked = { nodes = {}, nodeIds = {}, switchNodes = {} }
			for nid, node in pairs(tree.nodes) do
				if type(nid) == "number" and type(node) == "table" then
					if node.stats == nil then
						node.stats = {}
					end
					if node.sd == nil then
						node.sd = node.stats
					end
					if nodeLooksSinister(node) then
						node.sinister = true
					end
					if parseOverlay10ModLine and nodeHasOverlay10Lines(node) then
						tracked.nodes[#tracked.nodes + 1] = node
						tracked.nodeIds[nid] = true
					end
					if (node.isSwitchable or node.isMultipleChoiceVariant) and type(node.options) == "table" then
						for _, sw in pairs(node.options) do
							if type(sw) == "table" then
								if sw.stats == nil then
									sw.stats = {}
								end
								if sw.sd == nil then
									sw.sd = sw.stats
								end
								if parseOverlay10ModLine and nodeHasOverlay10Lines(sw) then
									tracked.switchNodes[#tracked.switchNodes + 1] = sw
									tracked.nodeIds[nid] = true
								end
							end
						end
					end
				end
			end
			trackedOverlayTreeNodes[tree] = tracked
		end
		for _, node in ipairs(tracked.nodes) do
			node.unknown = nil
			node.extra = nil
			tree:ProcessStats(node)
		end
		for _, sw in ipairs(tracked.switchNodes) do
			sw.unknown = nil
			sw.extra = nil
			tree:ProcessStats(sw)
		end
		if type(activeSpec) == "table" and activeSpec.tree == tree then
			for nid in pairs(tracked.nodeIds) do
				local sn = activeSpec.nodes and activeSpec.nodes[nid]
				if type(sn) == "table" then
					sn.unknown = nil
					sn.extra = nil
					tree:ProcessStats(sn)
				end
				local an = activeSpec.allocNodes and activeSpec.allocNodes[nid]
				if type(an) == "table" and an ~= sn then
					an.unknown = nil
					an.extra = nil
					tree:ProcessStats(an)
				end
			end
		end
	end

	local function syncAllLoadedTrees10(build)
		local mainObj = ctx.mainObj
		if not mainObj or type(mainObj.tree) ~= "table" then
			return
		end
		local activeSpec = build and build.spec
		for _, t in pairs(mainObj.tree) do
			syncTree10Nodes(t, activeSpec)
		end
	end

	-- Sync already-loaded trees immediately (TreeData/1_0 booted at pob2_bridge.lua:305)
	-- and hook Main:LoadTree for any trees loaded lazily later.
	if ctx.mainObj and type(ctx.mainObj.LoadTree) == "function" then
		local origLoadTree = ctx.mainObj.LoadTree
		function ctx.mainObj:LoadTree(treeVersion, ...)
			local wasCached = self.tree and self.tree[treeVersion] ~= nil
			local t = origLoadTree(self, treeVersion, ...)
			if t and not wasCached then
				syncTree10Nodes(t, nil)
			end
			return t
		end
	end
	syncAllLoadedTrees10(ctx.build)

	return syncAllLoadedTrees10
end

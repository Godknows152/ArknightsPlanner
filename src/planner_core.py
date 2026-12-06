"""Data model and calculations for a single-operator Arknights plan."""
from __future__ import annotations

import csv
import io
import json
import os
from collections import Counter
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", ROOT))
USER_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else ROOT
ACCOUNT_DIR = USER_ROOT / "account-data"
APP_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "ArknightsPlanner"
DATA_DIR = BUNDLE_ROOT / "work"


class PlannerError(ValueError):
    pass


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PlannerError(f"无法读取 JSON 文件：{path}\n{exc}") from exc


class GameData:
    def __init__(self) -> None:
        self.characters = load_json(DATA_DIR / "character_table.json")
        item_table = load_json(DATA_DIR / "item_table.json")
        self.items = item_table.get("items", {})
        self.exp_items = item_table.get("expItems", {})
        self.synthesis_recipes = load_json(DATA_DIR / "synthesis_recipes.json").get("recipes", {})
        self.const = load_json(DATA_DIR / "gamedata_const.json")
        skill_path = DATA_DIR / "skill_table.json"
        self.skills = load_json(skill_path) if skill_path.exists() else {}

    def operator_name(self, char_id: str) -> str:
        return self.characters.get(char_id, {}).get("name", char_id)

    def item_name(self, item_id: str) -> str:
        item = self.items.get(str(item_id), {})
        return item.get("name") or str(item_id)

    def item_rarity(self, item_id: str) -> int:
        item = self.items.get(str(item_id), {})
        raw = str(item.get("rarity", "TIER_1"))
        try:
            return int(raw.split("_")[-1])
        except ValueError:
            return 1

    def item_type(self, item_id: str) -> str:
        item = self.items.get(str(item_id), {})
        return str(item.get("itemType", "MATERIAL"))

    def skill_name(self, skill_id: str | None) -> str:
        if not skill_id:
            return ""
        levels = self.skills.get(skill_id, {}).get("levels", [])
        return str(levels[0].get("name") or skill_id) if levels else str(skill_id)

    def level_exp(self, rarity: int, current: int, target: int) -> int:
        """Exp to advance levels current -> target; level 1 needs no stored exp."""
        if target <= current:
            return 0
        group = 0 if rarity <= 2 else 1 if rarity <= 4 else 2
        curve = self.const["characterExpMap"][group]
        return sum(max(0, int(curve[level - 1])) for level in range(current, target))

    def level_lmd(self, rarity: int, current: int, target: int) -> int:
        """LMD to advance levels current -> target from the official game constants."""
        if target <= current:
            return 0
        group = 0 if rarity <= 2 else 1 if rarity <= 4 else 2
        curve = self.const["characterUpgradeCostMap"][group]
        return sum(max(0, int(curve[level - 1])) for level in range(current, target))

    def max_level(self, rarity: int, phase: int) -> int:
        caps = self.const["maxLevel"][rarity - 1]
        if phase >= len(caps):
            raise PlannerError("该干员没有此精英阶段。")
        return int(caps[phase])


def find_account_file() -> Path | None:
    search_dirs = [ACCOUNT_DIR]
    # A development build placed in dist/ can reuse account data in the project
    # root without copying private account JSON into the distribution folder.
    if getattr(sys, "frozen", False):
        adjacent_parent = USER_ROOT.parent / "account-data"
        if adjacent_parent != ACCOUNT_DIR:
            search_dirs.append(adjacent_parent)
    candidates = [path for folder in search_dirs if folder.is_dir() for path in folder.glob("*.json")]
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return candidates[0] if candidates else None


def account_operators(account: dict[str, Any]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for char in account.get("chars", []):
        cid = char.get("charId")
        if cid and cid not in result:
            result[cid] = char
    return result


def load_inventory(path: Path) -> dict[str, int]:
    """Read MAA's saved Markdown/CSV files plus its clipboard JSON formats."""
    if path.suffix.lower() in {".md", ".markdown"}:
        return _load_maa_markdown(path)
    if path.suffix.lower() == ".csv":
        return _load_maa_csv(path)

    return _parse_inventory_json(load_json(path))


def load_inventory_clipboard(text: str) -> dict[str, int]:
    """Parse MAA clipboard exports (ArkPlanner or Lolicon JSON)."""
    try:
        raw = json.loads(text.lstrip("\ufeff").strip())
    except (TypeError, json.JSONDecodeError) as exc:
        raise PlannerError("剪贴板内容不是可识别的 JSON。请在 MAA 中复制 ArkPlanner 或 Lolicon 仓库格式。") from exc
    return _parse_inventory_json(raw)


def _parse_inventory_json(raw: Any) -> dict[str, int]:
    if isinstance(raw, dict) and isinstance(raw.get("data"), dict) and raw.get("done") is True:
        raw = raw["data"]
    if isinstance(raw, dict) and raw.get("@type") == "@penguin-statistics/depot":
        rows = raw.get("items")
        if not isinstance(rows, list):
            raise PlannerError("ArkPlanner 导出缺少 items 数组。")
        return {
            str(row["id"]): _nonnegative_int(row.get("have", 0), f"材料 {row['id']}")
            for row in rows if isinstance(row, dict) and row.get("id") is not None
        }
    # Lolicon clipboard export: {"4001": 123, "30011": 4, ...}
    if isinstance(raw, dict) and raw and all(_is_item_id(k) and _is_count(v) for k, v in raw.items()):
        return {str(k): _nonnegative_int(v, f"材料 {k}") for k, v in raw.items()}
    # Some compatible exports wrap ArkPlanner's object.
    nested = raw.get("arkplanner", {}).get("object", {}) if isinstance(raw, dict) else {}
    if isinstance(nested, dict) and isinstance(nested.get("items"), list):
        return {
            str(row["id"]): _nonnegative_int(row.get("have", 0), f"材料 {row.get('id')}")
            for row in nested["items"] if isinstance(row, dict) and row.get("id") is not None
        }
    raise PlannerError("无法识别仓库 JSON。请确认复制的是 MAA 的 ArkPlanner 或 Lolicon 仓库导出内容。")


def _load_maa_csv(path: Path) -> dict[str, int]:
    try:
        text = path.read_text(encoding="utf-8-sig")
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if not reader.fieldnames:
            raise PlannerError("CSV 文件为空。")
        columns = {name.strip().lower(): name for name in reader.fieldnames if name}
        if not {"id", "name", "count"}.issubset(columns):
            raise PlannerError("MAA CSV 表头应为 ID,Name,Count。")
        return {
            _validate_item_id(row[columns["id"]]): _nonnegative_int(row[columns["count"]], "材料数量")
            for row in reader
            if row.get(columns["id"], "").strip()
        }
    except (OSError, UnicodeError, csv.Error) as exc:
        raise PlannerError(f"无法读取 MAA CSV 文件：{path}\n{exc}") from exc


def _load_maa_markdown(path: Path) -> dict[str, int]:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as exc:
        raise PlannerError(f"无法读取 MAA Markdown 文件：{path}\n{exc}") from exc
    header_index = next(
        (i for i, line in enumerate(lines)
         if [cell.strip().lower() for cell in line.strip().strip("|").split("|")] == ["id", "name", "count"]),
        None,
    )
    if header_index is None:
        raise PlannerError("未找到 MAA Markdown 表头：| ID | Name | Count |。")
    stock: dict[str, int] = {}
    for line in lines[header_index + 1:]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) != 3 or all(set(cell) <= {"-", ":", " "} for cell in cells):
            continue
        item_id = _validate_item_id(cells[0])
        stock[item_id] = _nonnegative_int(cells[2], f"材料 {item_id} 数量")
    return stock


def _validate_item_id(value: Any) -> str:
    item_id = str(value).strip()
    if not _is_item_id(item_id):
        raise PlannerError(f"MAA 导出中出现无效物品 ID：{item_id!r}。")
    return item_id


def _is_item_id(value: Any) -> bool:
    item_id = str(value)
    return bool(item_id) and all(
        char.isascii() and (char.isalnum() or char in "_-")
        for char in item_id
    )


def _is_count(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0


def _nonnegative_int(value: Any, label: str) -> int:
    try:
        parsed = int(value)
        if isinstance(value, float) and not value.is_integer():
            raise ValueError
        if isinstance(value, str) and str(parsed) != value.strip():
            raise ValueError
    except (TypeError, ValueError) as exc:
        raise PlannerError(f"{label} 数量不是非负整数。") from exc
    if parsed < 0:
        raise PlannerError(f"{label} 数量不能为负数。")
    return parsed


def resolve_synthesis_requirements(
    game: GameData, needed: dict[str, int] | Counter[str], inventory: dict[str, int]
) -> tuple[Counter[str], Counter[str]]:
    """Return raw requirements and synthesized outputs whose inputs are fully owned."""
    final: Counter[str] = Counter()
    pending_synthesis: Counter[str] = Counter()
    used_craftable_stock: Counter[str] = Counter()
    used_terminal_stock: Counter[str] = Counter()

    def expand(
        item_id: str, count: int, leaves: Counter[str], steps: Counter[str], path: tuple[str, ...] = ()
    ) -> None:
        if count <= 0:
            return
        recipe = game.synthesis_recipes.get(item_id)
        # Double chips have a special crafting recipe that is not included in
        # the generic recipe table: 2 matching chip packs + 1 chip catalyst.
        if recipe is None and game.item_name(item_id).endswith("双芯片"):
            try:
                chip_pack_id = str(int(item_id) - 1)
            except ValueError:
                chip_pack_id = ""
            if game.item_name(chip_pack_id).endswith("芯片组") and "32001" in game.items:
                recipe = {
                    "output_count": 1,
                    "inputs": [{"id": chip_pack_id, "count": 2}, {"id": "32001", "count": 1}],
                    "gold_cost": 0,
                }
        # Same-rarity profession-chip conversions are reciprocal; keep them as
        # direct material requirements instead of recursively converting them.
        can_expand = recipe is not None and all(
            game.item_rarity(str(cost["id"])) < game.item_rarity(item_id)
            for cost in recipe.get("inputs", [])
        )
        if not can_expand:
            leaves[item_id] += count
            return
        if item_id in path:
            raise PlannerError(f"材料合成配方存在循环：{' → '.join((*path, item_id))}")

        stock_left = max(0, int(inventory.get(item_id, 0)) - used_craftable_stock[item_id])
        used = min(count, stock_left)
        used_craftable_stock[item_id] += used
        shortage = count - used
        if shortage <= 0:
            return

        output_count = max(1, int(recipe.get("output_count", 1)))
        craft_runs = (shortage + output_count - 1) // output_count
        steps[item_id] += shortage
        next_path = (*path, item_id)
        for cost in recipe.get("inputs", []):
            expand(str(cost["id"]), craft_runs * int(cost.get("count", 0)), leaves, steps, next_path)
        gold_cost = craft_runs * int(recipe.get("gold_cost", 0))
        if gold_cost:
            expand("4001", gold_cost, leaves, steps, next_path)

    # Work highest-rarity demands first so shared stock allocation is stable.
    for item_id, count in sorted(needed.items(), key=lambda pair: (-game.item_rarity(str(pair[0])), str(pair[0]))):
        if item_id == "EXP":
            continue
        leaves: Counter[str] = Counter()
        steps: Counter[str] = Counter()
        expand(str(item_id), int(count), leaves, steps)
        final.update(leaves)

        fully_supplied = True
        for leaf_id, leaf_count in leaves.items():
            available = max(0, int(inventory.get(leaf_id, 0)) - used_craftable_stock[leaf_id] - used_terminal_stock[leaf_id])
            covered = min(leaf_count, available)
            used_terminal_stock[leaf_id] += covered
            if covered < leaf_count:
                fully_supplied = False
        if fully_supplied:
            pending_synthesis.update(steps)

    return final, pending_synthesis


def calculate(
    game: GameData,
    current: dict[str, Any],
    char_id: str,
    target_phase: int,
    target_level: int,
    target_skill_level: int,
    target_masteries: list[int],
    inventory: dict[str, int],
) -> dict[str, Any]:
    if char_id not in game.characters:
        raise PlannerError("游戏数据中没有找到该干员。")
    definition = game.characters[char_id]
    if current.get("charId") != char_id:
        raise PlannerError("当前干员记录与目标干员不匹配。")

    rarity = int(str(definition.get("rarity", "TIER_1")).split("_")[-1])
    phase = int(current.get("evolvePhase", 0))
    level = int(current.get("level", 1))
    if target_phase < phase or target_phase > 2:
        raise PlannerError("目标精英阶段必须在当前阶段与精英二之间。")
    max_level = game.max_level(rarity, target_phase)
    if not 1 <= target_level <= max_level:
        raise PlannerError(f"该干员目标阶段的等级范围是 1–{max_level}。")
    if target_phase == phase and target_level < level:
        raise PlannerError("目标等级低于当前等级；规划器暂不支持降级目标。")
    max_skill_level = 4 if target_phase == 0 else 7
    if not 1 <= target_skill_level <= max_skill_level:
        raise PlannerError(f"目标精英阶段的技能等级上限为 {max_skill_level}。")
    if any(target_masteries) and target_phase < 2:
        raise PlannerError("技能专精要求精英二，请把目标精英阶段设为 2。")
    if any(target_masteries) and target_skill_level < 7:
        raise PlannerError("专精前需要先把技能升到 7 级。")

    needed: Counter[str] = Counter()
    phase_costs = definition.get("phases", [])
    for next_phase in range(phase + 1, target_phase + 1):
        if next_phase < len(phase_costs):
            for cost in phase_costs[next_phase].get("evolveCost") or []:
                needed[str(cost["id"])] += int(cost.get("count", 0))

    gold_costs = game.const.get("evolveGoldCost", [])
    if rarity - 1 < len(gold_costs):
        for next_phase in range(phase + 1, target_phase + 1):
            row = gold_costs[rarity - 1]
            if next_phase - 1 < len(row) and int(row[next_phase - 1]) > 0:
                needed["4001"] += int(row[next_phase - 1])

    exp_required = 0
    level_lmd = 0
    # Promotion resets the operator's level to 1. Count all intermediate phases.
    if target_phase == phase:
        exp_required += game.level_exp(rarity, level, target_level)
        level_lmd += game.level_lmd(rarity, level, target_level)
    else:
        current_cap = game.max_level(rarity, phase)
        exp_required += game.level_exp(rarity, level, current_cap)
        level_lmd += game.level_lmd(rarity, level, current_cap)
        for p in range(phase + 1, target_phase):
            cap = game.max_level(rarity, p)
            exp_required += game.level_exp(rarity, 1, cap)
            level_lmd += game.level_lmd(rarity, 1, cap)
        exp_required += game.level_exp(rarity, 1, target_level)
        level_lmd += game.level_lmd(rarity, 1, target_level)
    # The account snapshot's exp is progress already banked toward the next level.
    exp_required = max(0, exp_required - int(current.get("exp", 0) or 0))
    if exp_required:
        needed["EXP"] += exp_required
    if level_lmd:
        needed["4001"] += level_lmd

    current_skill_level = int(current.get("mainSkillLvl", 1))
    skill_levels = definition.get("allSkillLvlup", [])
    if target_skill_level < current_skill_level:
        raise PlannerError("目标技能等级低于当前等级。")
    if target_skill_level > current_skill_level:
        for index in range(current_skill_level - 1, target_skill_level - 1):
            if index < len(skill_levels):
                for cost in skill_levels[index].get("lvlUpCost") or []:
                    needed[str(cost["id"])] += int(cost.get("count", 0))

    current_skills = {s.get("id"): int(s.get("specializeLevel", 0)) for s in current.get("skills", [])}
    skill_definitions = definition.get("skills", [])
    mastery_results = []
    for idx, wanted in enumerate(target_masteries):
        if idx >= len(skill_definitions):
            break
        skill = skill_definitions[idx]
        skill_id = skill.get("skillId")
        have = current_skills.get(skill_id, 0)
        if wanted < have or wanted > 3:
            raise PlannerError(f"技能 {idx + 1} 的专精目标必须在当前专精等级与 3 之间。")
        costs = skill.get("levelUpCostCond") or []
        if wanted and int(skill.get("unlockCond", {}).get("phase", "PHASE_0")[-1]) > target_phase:
            raise PlannerError(f"技能 {idx + 1} 在目标精英阶段尚未解锁。")
        for mastery in range(have, wanted):
            if mastery < len(costs):
                for cost in costs[mastery].get("levelUpCost") or []:
                    needed[str(cost["id"])] += int(cost.get("count", 0))
            mastery_results.append((idx + 1, mastery + 1))

    # Battle records are interchangeable by their EXP value. First deduct the
    # total EXP represented by every owned record, regardless of its grade.
    stock = dict(inventory)
    exp_records = sorted(
        ((str(item_id), int(meta["gainExp"])) for item_id, meta in game.exp_items.items()),
        key=lambda pair: (-pair[1], pair[0]),
    )
    inventory_exp = sum(
        max(0, int(inventory.get(item_id, 0))) * gain_exp
        for item_id, gain_exp in exp_records
    )
    exp_gap = max(0, exp_required - inventory_exp)

    # Convert only the remaining EXP deficit into a recommended record mix.
    # Fill with higher-value records first; round up at the lowest denomination.
    missing_records: dict[str, int] = {}
    remaining_exp = exp_gap
    for index, (record_id, gain_exp) in enumerate(exp_records):
        if index == len(exp_records) - 1:
            count = (remaining_exp + gain_exp - 1) // gain_exp if remaining_exp else 0
        else:
            count = remaining_exp // gain_exp
        if count:
            missing_records[record_id] = count
            remaining_exp = max(0, remaining_exp - count * gain_exp)

    # Remove record IDs from ordinary item-by-item subtraction. Their stock was
    # already pooled above, so one grade can cover the EXP requirement of another.
    for record_id, _ in exp_records:
        stock.pop(record_id, None)

    raw_materials = Counter({item_id: count for item_id, count in needed.items() if item_id != "EXP"})
    material_needed, pending_synthesis = resolve_synthesis_requirements(game, raw_materials, stock)

    rows = []
    if "EXP" in needed:
        rows.append({
            "id": "EXP",
            "kind": "exp_summary",
            "name": "作战记录经验（汇总）",
            "required": exp_required,
            "have": inventory_exp,
            "missing": exp_gap,
        })
        for record_id, gain_exp in exp_records:
            count = missing_records.get(record_id, 0)
            if count:
                rows.append({
                    "id": record_id,
                    "kind": "record_plan",
                    "name": f"建议补充：{game.item_name(record_id)}（{gain_exp:,} 经验/本）",
                    "required": "补充方案",
                    "have": "—",
                    "missing": count,
                })

    for item_id, count in material_needed.items():
        have = int(stock.get(item_id, 0))
        rows.append({"id": item_id, "kind": "material", "name": game.item_name(item_id), "rarity": game.item_rarity(item_id), "item_type": game.item_type(item_id), "required": count, "have": have, "missing": max(0, count - have)})
    for item_id, count in pending_synthesis.items():
        rows.append({"id": item_id, "kind": "synthesis_pending", "name": game.item_name(item_id), "rarity": game.item_rarity(item_id), "item_type": game.item_type(item_id), "required": count, "have": 0, "missing": count})
    rows.sort(key=lambda row: (row.get("kind") == "synthesis_pending", int(row.get("rarity", 1)) if row.get("kind") == "synthesis_pending" else row["missing"] == 0, row["name"] if row.get("kind") == "synthesis_pending" else -int(row.get("rarity", 1)), row["name"]))

    return {
        "operator": game.operator_name(char_id),
        "current": {"phase": phase, "level": level, "skill_level": current_skill_level},
        "target": {"phase": target_phase, "level": target_level, "skill_level": target_skill_level, "masteries": target_masteries},
        "materials": rows,
        "synthesis_version": 2,
        "_raw_materials": dict(raw_materials),
    }


def calculate_many(
    game: GameData,
    operators: dict[str, dict[str, Any]],
    plans: list[dict[str, Any]],
    inventory: dict[str, int],
) -> dict[str, Any]:
    """Aggregate multiple operator plans, subtracting the shared inventory once."""
    if not plans:
        raise PlannerError("请先添加至少一名干员的养成目标。")

    required: Counter[str] = Counter()
    details = []
    for plan in plans:
        char_id = str(plan.get("char_id", ""))
        current = operators.get(char_id)
        if current is None:
            raise PlannerError(f"账号数据中找不到干员记录：{char_id}")
        result = calculate(
            game, current, char_id, int(plan["phase"]), int(plan["level"]),
            int(plan["skill_level"]), [int(x) for x in plan["masteries"]], {},
        )
        raw_materials = result.pop("_raw_materials")
        required.update({str(item_id): int(count) for item_id, count in raw_materials.items()})
        for row in result["materials"]:
            if row.get("kind") == "exp_summary":
                required["EXP"] += int(row["required"])
        details.append({"plan": plan, "result": result})

    stock = dict(inventory)
    exp_records = sorted(
        ((str(item_id), int(meta["gainExp"])) for item_id, meta in game.exp_items.items()),
        key=lambda pair: (-pair[1], pair[0]),
    )
    inventory_exp = sum(
        max(0, int(inventory.get(item_id, 0))) * gain_exp
        for item_id, gain_exp in exp_records
    )
    exp_required = required.pop("EXP", 0)
    exp_gap = max(0, exp_required - inventory_exp)
    remaining_exp = exp_gap
    record_plan = []
    for index, (record_id, gain_exp) in enumerate(exp_records):
        count = ((remaining_exp + gain_exp - 1) // gain_exp if remaining_exp else 0) if index == len(exp_records) - 1 else remaining_exp // gain_exp
        if count:
            record_plan.append({"id": record_id, "name": game.item_name(record_id), "count": count, "gain_exp": gain_exp})
            remaining_exp = max(0, remaining_exp - count * gain_exp)
    for record_id, _ in exp_records:
        stock.pop(record_id, None)
    required, pending_synthesis = resolve_synthesis_requirements(game, required, stock)

    rows = []
    if exp_required:
        rows.append({
            "id": "EXP",
            "kind": "exp_summary",
            "name": "作战记录经验（汇总）",
            "rarity": 5,
            "item_type": "EXP",
            "required": exp_required,
            "have": inventory_exp,
            "missing": exp_gap,
        })
    for item_id, count in required.items():
        have = max(0, int(stock.get(item_id, 0)))
        rows.append({
            "id": item_id,
            "kind": "material",
            "name": game.item_name(item_id),
            "rarity": game.item_rarity(item_id),
            "item_type": game.item_type(item_id),
            "required": count,
            "have": have,
            "missing": max(0, count - have),
        })
    for item_id, count in pending_synthesis.items():
        rows.append({
            "id": item_id,
            "kind": "synthesis_pending",
            "name": game.item_name(item_id),
            "rarity": game.item_rarity(item_id),
            "item_type": game.item_type(item_id),
            "required": count,
            "have": 0,
            "missing": count,
        })
    rows.sort(key=lambda row: (row.get("kind") == "synthesis_pending", int(row.get("rarity", 1)) if row.get("kind") == "synthesis_pending" else row["missing"] == 0, row["name"] if row.get("kind") == "synthesis_pending" else -int(row.get("rarity", 1)), row["name"]))
    missing_total = sum(int(row["missing"]) for row in rows if row["id"] != "EXP" and row.get("kind") != "synthesis_pending")
    return {
        "materials": rows,
        "synthesis_version": 2,
        "record_plan": record_plan,
        "details": details,
        "operator_count": len(details),
        "shortage_count": sum(1 for row in rows if row["missing"] > 0 and row.get("kind") != "synthesis_pending"),
        "missing_total": missing_total,
        "exp_required": exp_required,
        "exp_inventory": inventory_exp,
        "exp_gap": exp_gap,
    }

"""Arknights multi-operator development planner desktop application (light UI via pywebview)."""
from __future__ import annotations

from pathlib import Path
import ctypes
import json
import os
import threading
from ctypes import wintypes
from typing import Any

import requests
from pypinyin import Style, lazy_pinyin
import webview
from read_account import SklandClient, SklandError

from planner_core import (
    ACCOUNT_DIR,
    APP_DATA_DIR,
    BUNDLE_ROOT,
    GameData,
    PlannerError,
    account_operators,
    calculate,
    calculate_many,
    find_account_file,
    load_inventory,
    load_inventory_clipboard,
    load_json,
)


def _ui_entry() -> Path:
    bundled = BUNDLE_ROOT / "src" / "ui" / "index.html"
    if bundled.exists():
        return bundled
    return Path(__file__).resolve().parent / "ui" / "index.html"


class PlannerBridge:
    def __init__(self) -> None:
        self._window: webview.Window | None = None
        self._login_window: webview.Window | None = None
        self._login_window_lock = threading.RLock()
        self._skland_client: SklandClient | None = None
        self._skland_roles: list[dict[str, Any]] = []
        self.game = GameData()
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.account_path: Path | None = None
        self.inventory_path: Path | None = None
        self.owned: dict[str, dict[str, Any]] = {}
        self.inventory: dict[str, int] = {}
        self.planner_state: dict[str, Any] = {"plans": [], "result": None, "filter": "all"}
        self._load_persistent_inventory()
        self._load_persistent_planner_state()

        cached_account = APP_DATA_DIR / "account.json"
        first_account = cached_account if cached_account.exists() else find_account_file()
        if first_account:
            try:
                self._load_account_file(first_account)
            except PlannerError:
                pass

    def bind_window(self, window: webview.Window) -> None:
        self._window = window

    def _create_login_window(self, hidden: bool = False) -> webview.Window:
        with self._login_window_lock:
            if self._login_window is not None:
                return self._login_window
            login_window = webview.create_window(
                title="森空岛官方登录",
                url="https://www.skland.com/",
                width=1100,
                height=780,
                min_size=(820, 620),
                hidden=hidden,
                background_color="#ffffff",
            )
            if login_window is None:
                raise SklandError("无法创建森空岛登录窗口。")
            self._login_window = login_window
            return login_window

    def close_login_window(self, *_args: Any) -> None:
        with self._login_window_lock:
            login_window = self._login_window
            self._login_window = None
        if login_window is not None:
            login_window.destroy()

    def _load_account_file(self, path: Path) -> None:
        account = load_json(path)
        if not isinstance(account, dict) or not isinstance(account.get("chars"), list):
            raise PlannerError("这不是森空岛玩家信息 JSON（缺少 chars 数组）。")
        self.owned = account_operators(account)
        self.account_path = path

    def _serialize_operators(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for cid, char in self.owned.items():
            definition = self.game.characters.get(cid)
            if not definition:
                continue
            rarity = int(str(definition.get("rarity", "TIER_1")).split("_")[-1])
            phase = int(char.get("evolvePhase", 0))
            level = int(char.get("level", 1))
            max_phase = min(2, len(definition.get("phases", [])) - 1)
            level_caps = {
                str(p): self.game.max_level(rarity, p)
                for p in range(0, max_phase + 1)
            }
            owned_skills = {
                s.get("id"): int(s.get("specializeLevel", 0))
                for s in char.get("skills", [])
            }
            skills_meta = []
            for idx, skill_def in enumerate(definition.get("skills", [])[:3]):
                sid = skill_def.get("skillId")
                unlock_raw = str(skill_def.get("unlockCond", {}).get("phase", "PHASE_0"))
                try:
                    unlock_phase = int(unlock_raw.split("_")[-1])
                except ValueError:
                    unlock_phase = 0
                skills_meta.append({
                    "index": idx,
                    "skill_id": sid,
                    "name": self.game.skill_name(sid) or f"技能 {idx + 1}",
                    "specialize": owned_skills.get(sid, 0),
                    "unlock_phase": unlock_phase,
                })
            operator_name = self.game.operator_name(cid)
            rows.append({
                "char_id": cid,
                "name": operator_name,
                "pinyin": "".join(lazy_pinyin(operator_name)).lower(),
                "pinyin_initials": "".join(lazy_pinyin(operator_name, style=Style.FIRST_LETTER)).lower(),
                "rarity": rarity,
                "profession": definition.get("profession", ""),
                "phase": phase,
                "level": level,
                "max_phase": max_phase,
                "level_caps": level_caps,
                "skill_level": int(char.get("mainSkillLvl", 1)),
                "skills": skills_meta,
            })
        rows.sort(key=lambda item: (-item["rarity"], -item["phase"], -item["level"], item["name"]))
        return rows

    def _source_summary(self) -> dict[str, Any]:
        inventory_label = "本机已保存仓库" if self.inventory_path and self.inventory_path.name == "inventory.json" else (self.inventory_path.name if self.inventory_path else "")
        return {
            "account": (
                {"file": "森空岛账号", "count": len(self.owned)}
                if self.account_path
                else None
            ),
            "inventory": (
                {"file": inventory_label, "count": len(self.inventory)}
                if self.inventory
                else None
            ),
        }

    def get_initial_state(self) -> dict[str, Any]:
        data = self._source_summary()
        data["operators"] = self._serialize_operators()
        data["planner_state"] = self.planner_state
        if self.account_path:
            data["status"] = f"已载入本机保存的森空岛资料，共 {len(data['operators'])} 名可规划干员；需要时可登录并刷新"
        else:
            data["status"] = "点击“登录森空岛”完成认证，再同步绑定角色资料"
        return {"ok": True, "data": data}

    def _load_persistent_inventory(self) -> None:
        path = APP_DATA_DIR / "inventory.json"
        if not path.exists():
            return
        try:
            payload = load_json(path)
            rows = payload.get("items", {}) if isinstance(payload, dict) else {}
            if isinstance(rows, dict):
                self.inventory = {str(key): int(value) for key, value in rows.items() if int(value) >= 0}
                self.inventory_path = path
        except (PlannerError, TypeError, ValueError):
            self.inventory = {}

    def _save_inventory(self, stock: dict[str, int], source: str) -> None:
        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        target = APP_DATA_DIR / "inventory.json"
        target.write_text(json.dumps({"source": source, "items": stock}, ensure_ascii=False, indent=2), encoding="utf-8")
        self.inventory_path = target

    def _load_persistent_planner_state(self) -> None:
        path = APP_DATA_DIR / "planner_state.json"
        if not path.exists():
            return
        try:
            payload = load_json(path)
            if not isinstance(payload, dict):
                return
            plans = payload.get("plans", [])
            result = payload.get("result")
            saved_filter = payload.get("filter", "all")
            if isinstance(plans, list) and (result is None or isinstance(result, dict)):
                self.planner_state = {
                    "plans": plans,
                    "result": result,
                    "filter": saved_filter if saved_filter in {"all", "missing", "ready"} else "all",
                }
        except PlannerError:
            self.planner_state = {"plans": [], "result": None, "filter": "all"}

    def save_planner_state(
        self, plans: list[dict[str, Any]], result: dict[str, Any] | None, saved_filter: str = "all"
    ) -> dict[str, Any]:
        if not isinstance(plans, list) or (result is not None and not isinstance(result, dict)):
            return {"ok": False, "error": "待养成清单或计算结果格式无效。"}
        if saved_filter not in {"all", "missing", "ready"}:
            saved_filter = "all"
        payload = {"version": 1, "plans": plans, "result": result, "filter": saved_filter}
        try:
            APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
            target = APP_DATA_DIR / "planner_state.json"
            temp = target.with_suffix(".json.tmp")
            temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            temp.replace(target)
            self.planner_state = {"plans": plans, "result": result, "filter": saved_filter}
            return {"ok": True}
        except (OSError, TypeError, ValueError) as exc:
            return {"ok": False, "error": f"保存养成清单失败：{exc}"}

    def open_skland_login(self) -> dict[str, Any]:
        try:
            login_window = self._create_login_window(hidden=False)
            login_window.show()
            login_window.restore()
            login_window.load_url("https://www.skland.com/")
            return {"ok": True, "message": "请在打开的森空岛官方页面完成登录，然后回到本程序点击“同步账号资料”。"}
        except (SklandError, RuntimeError) as exc:
            return {"ok": False, "error": str(exc)}

    def _read_skland_login_token(self) -> str:
        login_window = self._create_login_window(hidden=True)
        loaded = threading.Event()

        def on_loaded(*_args: Any) -> None:
            loaded.set()

        login_window.events.loaded += on_loaded
        try:
            login_window.load_url("https://web-api.skland.com/account/info/hg")
            if not loaded.wait(35):
                raise SklandError("等待森空岛认证信息超时。请确认登录页面已加载后重试。")
            body = login_window.evaluate_js("document.body ? document.body.innerText : ''")
            try:
                response = json.loads(str(body or "").strip())
            except json.JSONDecodeError as exc:
                raise SklandError("认证页面没有返回预期 JSON。请先在森空岛登录页面完成登录。") from exc
            if response.get("code") != 0 or not response.get("data", {}).get("content"):
                message = response.get("message") or response.get("msg") or "没有找到有效登录会话"
                raise SklandError(f"未读取到森空岛登录状态：{message}。请在打开的官方页面登录后再同步。")
            return str(response["data"]["content"])
        finally:
            login_window.events.loaded -= on_loaded
            self.close_login_window()

    def prepare_skland_sync(self) -> dict[str, Any]:
        try:
            token = self._read_skland_login_token()
            self._skland_client = SklandClient(token)
            self._skland_roles = self._skland_client.bindings()
            if not self._skland_roles:
                self._skland_client = None
                return {"ok": False, "error": "当前森空岛账号没有绑定明日方舟角色，请确认登录账号。"}
            roles = [{
                "uid": str(role.get("uid", "")),
                "nickname": str(role.get("nickName") or role.get("nickname") or "未知昵称"),
                "channel": str(role.get("channelName") or "未知渠道"),
            } for role in self._skland_roles]
            return {"ok": True, "roles": roles, "message": f"读取到 {len(roles)} 个绑定角色，请选择要同步的游戏角色。"}
        except (SklandError, requests.RequestException, OSError, ValueError) as exc:
            self._skland_client = None
            return {"ok": False, "error": str(exc)}

    def fetch_skland_player(self, uid: str) -> dict[str, Any]:
        if not self._skland_client:
            return {"ok": False, "error": "认证会话已失效，请重新同步森空岛账号。"}
        role = next((item for item in self._skland_roles if str(item.get("uid")) == str(uid)), None)
        if role is None:
            return {"ok": False, "error": "所选角色不在当前登录账号的绑定列表中。"}
        try:
            payload = self._skland_client.player_info(str(uid))
            target = APP_DATA_DIR / "account.json"
            target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self._load_account_file(target)
            self._skland_client = None
            self._skland_roles = []
            data = self._source_summary()
            data["operators"] = self._serialize_operators()
            data["status"] = f"森空岛资料同步成功：{role.get('nickName', '游戏角色')}（{role.get('channelName', '未知渠道')}），共 {len(data['operators'])} 名干员。登录状态保存在本机，下次可直接同步。"
            return {"ok": True, "data": data}
        except (SklandError, requests.RequestException, OSError, ValueError) as exc:
            self._skland_client = None
            return {"ok": False, "error": f"同步森空岛资料失败：{exc}"}

    def choose_inventory(self) -> dict[str, Any]:
        if not self._window:
            return {"ok": False, "error": "窗口尚未就绪"}
        paths = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            directory=str(Path.cwd()),
            allow_multiple=False,
            file_types=(
                "MAA 仓库导出 (*.md;*.markdown;*.csv;*.json)",
                "Markdown (*.md;*.markdown)",
                "CSV (*.csv)",
                "JSON (*.json)",
            ),
        )
        if not paths:
            return {"ok": False, "cancelled": True}
        chosen = Path(paths[0])
        try:
            stock = load_inventory(chosen)
        except PlannerError as exc:
            return {"ok": False, "error": str(exc)}
        self.inventory = stock
        self._save_inventory(stock, chosen.name)
        data = self._source_summary()
        data["status"] = f"已导入并保存仓库清单「{chosen.name}」，共 {len(stock)} 种物品"
        return {"ok": True, "data": data}

    @staticmethod
    def _read_clipboard_text() -> str:
        if os.name != "nt":
            raise PlannerError("直接读取系统剪贴板目前仅支持 Windows。")
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.GetClipboardData.argtypes = [wintypes.UINT]
        user32.GetClipboardData.restype = wintypes.HANDLE
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalUnlock.restype = wintypes.BOOL
        kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalSize.restype = ctypes.c_size_t
        if not user32.OpenClipboard(None):
            raise PlannerError("无法读取系统剪贴板，请关闭占用剪贴板的程序后重试。")
        handle = None
        pointer = None
        try:
            # CF_UNICODETEXT = 13
            handle = user32.GetClipboardData(13)
            if not handle:
                raise PlannerError("剪贴板中没有文本。请先在 MAA 选择 ArkPlanner 或 Lolicon 格式并复制仓库。")
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise PlannerError("无法锁定剪贴板文本。请重试。")
            size = kernel32.GlobalSize(handle)
            return ctypes.wstring_at(pointer, size // ctypes.sizeof(ctypes.c_wchar)).split("\x00", 1)[0]
        finally:
            if pointer:
                kernel32.GlobalUnlock(handle)
            user32.CloseClipboard()

    def import_inventory_clipboard(self) -> dict[str, Any]:
        try:
            text = self._read_clipboard_text()
            stock = load_inventory_clipboard(text)
            self.inventory = stock
            self._save_inventory(stock, "MAA 剪贴板")
            data = self._source_summary()
            data["status"] = f"已从剪贴板导入并保存 MAA 仓库，共 {len(stock)} 种物品"
            return {"ok": True, "data": data}
        except (PlannerError, OSError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    def validate_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        try:
            char_id = str(plan.get("char_id", ""))
            current = self.owned.get(char_id)
            if current is None:
                raise PlannerError("账号数据中找不到该干员。")
            calculate(
                self.game,
                current,
                char_id,
                int(plan["phase"]),
                int(plan["level"]),
                int(plan["skill_level"]),
                [int(x) for x in plan.get("masteries", [0, 0, 0])],
                {},
            )
            return {"ok": True}
        except (PlannerError, ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc)}

    def calculate_plans(self, plans: list[dict[str, Any]]) -> dict[str, Any]:
        try:
            result = calculate_many(self.game, self.owned, plans, self.inventory)
            return {"ok": True, "data": result}
        except (PlannerError, ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc)}


def main() -> None:
    bridge = PlannerBridge()
    ui_path = _ui_entry()
    window = webview.create_window(
        title="罗德岛干员养成规划 · Rhodes Planning Studio",
        url=ui_path.as_uri(),
        js_api=bridge,
        width=1360,
        height=880,
        min_size=(1060, 720),
        background_color="#f5f7fb",
    )
    bridge.bind_window(window)
    # The login WebView is created only when requested. This avoids a second
    # Chromium view during ordinary planner use and closes it after token reads.
    window.events.closed += bridge.close_login_window
    webview.start(debug=False, private_mode=False, storage_path=str(APP_DATA_DIR / "webview-profile"))


if __name__ == "__main__":
    main()

"""Read-only local client for the unofficial Skland player-info endpoints."""
from __future__ import annotations

import getpass
import hashlib
import hmac
import json
import time
from pathlib import Path
from urllib.parse import urlencode

import requests

BASE = "https://zonai.skland.com"
GRANT_URL = "https://as.hypergryph.com/user/oauth2/v2/grant"
CRED_URL = f"{BASE}/api/v1/user/auth/generate_cred_by_code"
BINDING_URL = f"{BASE}/api/v1/game/player/binding"
INFO_URL = f"{BASE}/api/v1/game/player/info"
APP_CODE = "4ca99fa6b56cc2ba"
UA = "Skland/1.0.1 (com.hypergryph.skland; build:100001014; Android 31; ) Okhttp/4.11.0"
TIMEOUT = 20


class SklandError(RuntimeError):
    pass


class SklandClient:
    def __init__(self, token: str):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA})
        self.cred, self.sign_token = self._authorize(token)

    def _json(self, response: requests.Response) -> dict:
        response.raise_for_status()
        try:
            return response.json()
        except ValueError as exc:
            raise SklandError("服务端没有返回 JSON；接口或登录流程可能已变化。") from exc

    def _authorize(self, token: str) -> tuple[str, str]:
        """Exchange a user-supplied Hypergryph session token; never persist it."""
        try:
            parsed = json.loads(token)
            token = parsed.get("data", {}).get("content", token)
        except (ValueError, AttributeError):
            pass
        grant_resp = self._json(self.session.post(
            GRANT_URL,
            json={"appCode": APP_CODE, "token": token, "type": 0},
            timeout=TIMEOUT,
        ))
        if grant_resp.get("status") != 0:
            raise SklandError(f"获取森空岛授权码失败：{grant_resp.get('msg', '未知错误')}")
        cred_resp = self._json(self.session.post(
            CRED_URL,
            json={"kind": 1, "code": grant_resp["data"]["code"]},
            timeout=TIMEOUT,
        ))
        if cred_resp.get("code") != 0:
            raise SklandError(
                f"获取森空岛凭证失败：{cred_resp.get('message', '未知错误')}。"
                "森空岛可能要求更新的设备校验或登录流程。"
            )
        data = cred_resp["data"]
        if not data.get("cred") or not data.get("token"):
            raise SklandError("认证响应缺少 cred/token，无法对后续只读请求签名。")
        return data["cred"], data["token"]

    def _signed_headers(self, path: str, query: str = "") -> dict[str, str]:
        timestamp = str(int(time.time()) - 2)
        sign_header = {"platform": "", "timestamp": timestamp, "dId": "", "vName": ""}
        header_json = json.dumps(sign_header, separators=(",", ":"), ensure_ascii=False)
        raw = path + query + timestamp + header_json
        mac = hmac.new(self.sign_token.encode(), raw.encode(), hashlib.sha256).hexdigest()
        signature = hashlib.md5(mac.encode()).hexdigest()
        return {
            "cred": self.cred,
            "sign": signature,
            **sign_header,
        }

    def bindings(self) -> list[dict]:
        path = "/api/v1/game/player/binding"
        response = self.session.get(
            BINDING_URL,
            headers=self._signed_headers(path),
            timeout=TIMEOUT,
        )
        result = self._json(response)
        if result.get("code") != 0:
            raise SklandError(f"读取绑定角色失败：{result.get('message', '未知错误')}")
        roles = []
        for app in result.get("data", {}).get("list", []):
            if app.get("appCode") == "arknights":
                roles.extend(app.get("bindingList", []))
        return roles

    def player_info(self, uid: str) -> dict:
        path = "/api/v1/game/player/info"
        query = urlencode({"uid": uid})
        response = self.session.get(
            f"{INFO_URL}?{query}",
            headers=self._signed_headers(path, query),
            timeout=TIMEOUT,
        )
        result = self._json(response)
        if result.get("code") != 0:
            raise SklandError(f"读取玩家数据失败：{result.get('message', '未知错误')}")
        return result.get("data", {})


def main() -> int:
    print("森空岛只读数据读取器（非官方接口）")
    print("凭证只在本次进程内存中使用，不会写入文件。\n")
    print("请先在自己的浏览器登录森空岛官方网页，再按下方指引复制会话信息。")
    print("安全提示：会话 token 等同登录凭证；不要发给任何人或粘贴到聊天。")
    token = getpass.getpass("鹰角/森空岛会话 token（输入不回显）: ").strip()
    if not token:
        print("未输入凭证，已退出。")
        return 2
    try:
        client = SklandClient(token)
        roles = client.bindings()
        if not roles:
            print("账号下没有读取到明日方舟绑定角色。请确认登录的森空岛账号已绑定该 B 服角色。")
            return 1
        print("\n已绑定的明日方舟角色：")
        for i, role in enumerate(roles, 1):
            print(f"{i}. {role.get('nickName', '未知昵称')} | UID {role.get('uid', '?')} | "
                  f"渠道 {role.get('channelName', '未知')} | channelMasterId {role.get('channelMasterId', '?')}")
        choice = input("选择要读取的角色序号（回车退出）: ").strip()
        if not choice:
            return 0
        idx = int(choice) - 1
        if idx < 0 or idx >= len(roles):
            raise SklandError("角色序号超出范围。")
        role = roles[idx]
        payload = client.player_info(str(role["uid"]))
        out_dir = Path("account-data")
        out_dir.mkdir(exist_ok=True)
        filename = out_dir / f"arknights_{role['uid']}.json"
        filename.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        status = payload.get("status", {})
        print(f"\n读取成功：{status.get('name', role.get('nickName', '角色'))}（渠道：{role.get('channelName', '未知')}）")
        print(f"干员条目：{len(payload.get('chars', []))}；输出文件：{filename}")
        print("此项目目前只读玩家资料与接口返回数据，不执行签到或游戏内操作。")
        return 0
    except (requests.RequestException, SklandError, KeyError, ValueError) as exc:
        print(f"读取失败：{exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

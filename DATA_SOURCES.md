# 数据来源与限制

- MAA 仓库识别能力：MAA 官方使用文档 <https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/dev-v2/docs/zh-cn/manual/introduction/tools.md>。
- MAA 当前导出实现：<https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/dev-v2/src/MaaWpfGui/ViewModels/UI/ToolboxViewModel.cs>。Markdown 表头为 `| ID | Name | Count |`，CSV 表头为 `ID,Name,Count`；ArkPlanner/Lolicon 为复制到剪贴板的 JSON 字符串。
- 明日方舟静态数据：本地 `work/character_table.json`、`work/item_table.json`、`work/gamedata_const.json`，字段来自社区整理的游戏客户端数据。游戏名称、数值和素材归其权利人所有；非官方数据快照可能滞后于游戏更新。
- 工坊合成配方：MAA 的 [item_index.json](https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/dev-v2/resource/item_index.json) 提供物品索引；本程序将本地 `work/item_table.json` 的 `buildingProductList` 配方引用与 [Kengxxiao `building_data.json`](https://github.com/Kengxxiao/ArknightsGameData/blob/9a71210244df6a1db918b9637a43418c4727a5fd/zh_CN/gamedata/excel/building_data.json) 中的 `workshopFormulas` 合并，整理为 `work/synthesis_recipes.json`。仅递归展开输入材料稀有度低于产物的配方，并计入龙门币费用；同阶芯片互转作为直接材料需求，概率副产物不计入。
- 森空岛玩家资料：通过用户在应用内登录后的森空岛绑定角色/玩家资料接口读取，并保存在本机 `%LOCALAPPDATA%\ArknightsPlanner`；账号快照和会话 Cookie 均为敏感本地数据，不得公开。鹰角会话 token 不写入应用文件。

该工具为非官方个人辅助程序，材料需求按静态数据计算，不能替代游戏内最终显示。若数据版本或游戏规则变化，请先核对后再据此规划。

# 蓝色星原 Wiki · AstrBot 插件

《蓝色星原：旅谣》资料查询插件，数据来自 [promilia.wiki](https://promilia.wiki)。
全部指令以 `ap` 开头，支持别名、分类筛选、卡片出图，以及商店刷新 / 商品价格订阅推送。

![帮助](docs/preview/help.png)

| 角色详情 | 列表 |
|---|---|
| ![详情](docs/preview/detail.png) | ![列表](docs/preview/list.png) |

![商店](docs/preview/shop.png)

## 功能

- **16 个图鉴分类**：角色 23、奇波 215、装备 147、灵子 77、物品 1220、料理 253、家园 1831、成就 456、副本 170、日渡尘影 35、奇波对决 93、敌人 390、载具 16、阅读物 114、教程 370、剧情 162，共 **5572 条**。
- **内置别名**：`ap阿比攻略` = `ap阿比图鉴` = `ap阿比`；`ap角色` = `ap英雄` = `ap人物`。
- **分类 → 筛选 → 详情** 三层渐进：先 `ap图鉴` 看总览，再 `ap奇波` 看列表，最后 `ap奇波 火` / `ap小芽狐` 精确定位。
- **图片卡片**：帮助面板、详情卡、列表卡、商店卡。优先走 AstrBot 官方文转图；连不上时自动用本机 Chrome/Edge 无头渲染兜底，无需 playwright。
- **定时订阅**：`ap订阅家园商店` 每日 04:00 推送限购摘要；`ap订阅涨价货物` 推送收购行情变化。两种推送都是图片卡片，渲染失败自动退回文字。
- **断网可用**：随包缓存了 16 个模块的目录数据，站点不通时列表仍能查。

## 安装

```bash
cd AstrBot/data/plugins
git clone https://github.com/zhulinyv/astrbot_plugin_promilia_wiki
```

也可以直接下载 [发布包 v1.0.0](https://github.com/zhulinyv/astrbot_plugin_promilia_wiki/releases/download/v1.0.0/astrbot_plugin_promilia_wiki-1.0.0.zip) 解压到 `data/plugins/`。

或在 WebUI「插件市场」搜索「蓝色星原」安装。依赖 `pypinyin`、`rapidfuzz`（可选，缺了会自动降级为纯文本匹配）。

## 指令

| 指令 | 别名 | 说明 |
|---|---|---|
| `ap` / `ap帮助` | `aphelp` `ap菜单` `ap指令` | 帮助图 |
| `ap图鉴` | `ap分类` `ap目录` | 16 个分类总览 |
| `ap角色` | `ap英雄` `ap人物` | 角色列表 |
| `ap奇波` | `ap宠物` `ap精灵` | 奇波列表 |
| `ap装备` | `ap武器` `ap防具` `ap饰品` | 装备列表 |
| `ap灵子` `ap物品` `ap料理` `ap家园` `ap成就` `ap副本` `ap敌人` `ap载具` `ap阅读物` `ap教程` `ap剧情` `ap日渡尘影` `ap奇波对决` | 见 `ap帮助` | 其余分类 |
| `ap阿比` | `ap阿比攻略` `ap阿比图鉴` `ap阿比详情` | 条目详情 |
| `ap寒悠悠技能` | `ap寒悠悠天赋` | 只看技能段落 |
| `ap奇波 火` | `ap奇波 元素=火` | 按属性/稀有度/职业等筛选 |
| `ap角色 5星` | `ap装备 5星` | 按稀有度筛选 |
| `ap商店` | `ap限购` `ap刷新` | 家园商店限购总览 |
| `ap商店 种子` | `ap商店 每周` | 按关键词 / 刷新周期筛选商品 |
| `ap订阅 每日` / `每周` / `每月` | `ap提醒 每周` | 订阅限购刷新推送 |
| `ap订阅 金麦种子` | `ap关注 金麦种子` | 订阅该商品价格变动 |
| `ap订阅列表` | `ap我的订阅` | 查看订阅 |
| `ap取消订阅 每周` / `ap取消订阅 全部` | `ap退订 …` | 取消订阅 |
| `ap更新数据` | `ap同步` | 刷新站点缓存（管理员） |
| `ap资源包` / `ap资源包 本地` | `ap图片包` | 下载直链包 / 安装数据目录里的 `assets-pack.zip`（管理员） |
| `ap关于` | `ap状态` | 版本与连通性 |

> 插件不强制唤醒前缀：`ap帮助`、`/ap帮助`、`@机器人 ap帮助` 都能触发；以 `ap` 开头但不像指令的句子（如 `apple好吃`）会被放行给 LLM。

## 数据来源

站点把全部内容暴露成了静态 gzip JSON：

```
https://promilia.wiki/content/v2/catalogs/{module}.json.gz      # 目录（含分类、图标、摘要）
https://promilia.wiki/content/v2/details/{module}/{id}.json.gz  # 详情（属性、技能、材料）
https://promilia.wiki/media/...                                 # 图片
```

- 目录数据随包内置（`data/index.json`，1.6MB，加载约 15ms），保证离线可用。
- 详情按需拉取并缓存 7 天，放在 `data/plugin_data/astrbot_plugin_promilia_wiki/cache/`。
- 站点版本号会显示在帮助卡右上角（当前 `1.0.0.30`）。数据更新后重新执行 `python scripts/build_data.py` 即可刷新索引。

## 图片资源包

插件发布包控制在 16MB 以内，只内置角色头像与分类图标（约 2.3MB）。其余图片默认从 `promilia.wiki` 在线加载；装了离线包后改为全本地，速度更快，也能在没有外网的环境下用。

### 两种包

| 文件 | 大小 | 内容 | 适合 |
| --- | --- | --- | --- |
| `assets-pack.zip` | 152 MB / 4239 张 | **全离线**：列表缩略图、技能图标、推荐奇波/灵子/装备图标、立绘等 | 推荐 |
| `assets-full.zip` | 22.7 MB / 1528 张 | 仅列表缩略图 + 角色头像（旧版轻量包） | 只想加速列表 |

两个包都在 [Release v1.0.0](https://github.com/zhulinyv/astrbot_plugin_promilia_wiki/releases/tag/v1.0.0)：

```
https://github.com/zhulinyv/astrbot_plugin_promilia_wiki/releases/download/v1.0.0/assets-pack.zip
https://github.com/zhulinyv/astrbot_plugin_promilia_wiki/releases/download/v1.0.0/assets-full.zip
```

### 手动下载并使用（以完整包为例）

1. 下载 `assets-pack.zip`，**不要解压**。
2. 找到插件数据目录：

   ```
   <AstrBot 根目录>/data/plugin_data/astrbot_plugin_promilia_wiki/
   ```

   例如本项目是 `astrbot_home/data/plugin_data/astrbot_plugin_promilia_wiki/`。也可以打开 AstrBot WebUI →「插件管理」→「蓝色星原 Wiki」查看它的数据目录。
3. 把文件放进去，保持文件名为 `assets-pack.zip`：

   ```
   <AstrBot 根目录>/data/plugin_data/astrbot_plugin_promilia_wiki/assets-pack.zip
   ```

4. 在群里或私聊机器人发送：

   ```
   ap资源包 本地
   ```

   插件会自动解压到同目录的 `assets_pack/`，解压 4239 个文件约需 10 秒。
5. 发送 `ap关于` 确认，出现「图片：离线包已安装」即生效。

> 也可以跳过第 3–4 步：自己把 zip 解压成 `assets_pack/` 目录放在同一位置，然后重启 AstrBot，效果相同。
> 装包后渲染会自动切到本地浏览器模式——远程文转图取不到 `file://` 图片。

### 让机器人自己下载

不想手动搬文件的话，把 `assets-pack.zip` 的直链填进配置 **「离线图片包下载地址」**（`assets_pack_url`），管理员发送 `ap资源包` 即可。

### 自己重新生成

```bash
python scripts/build_data.py                          # 缩略图包 dist/assets-full.zip
python scripts/build_assets_full.py --raw --workers 40 # 全离线包 dist/assets-pack.zip，原图直存
python scripts/build_assets_full.py --dry-run          # 只统计会下载哪些图片
```

脚本会把图片按原 URL 路径镜像存放，运行时直接按路径命中，不需要额外映射。`/api/media/` 下的灵子原画（2400×1350，单张 1–3MB）不在包内——卡片用的是索引小图。

未安装任何包时自动退回在线图片，功能不受影响，只是加载稍慢。

## 配置

| 配置项 | 默认 | 说明 |
|---|---|---|
| `enable_image` | true | 关闭后全部改纯文本 |
| `render_mode` | auto | auto=先官方文转图后本地浏览器；official=仅官方；local=仅本地浏览器 |
| `local_render_fallback` | true | 官方文转图失败时用本机 Chrome/Edge 兜底 |
| `image_quality` | 88 | 卡片 JPEG 质量 |
| `card_max_items` | 24 | 列表卡最多条目数 |
| `enable_scheduler` | true | 定时推送总开关 |
| `price_check_hours` | 6 | 价格巡检间隔 |
| `assets_mode` | auto | auto / online / local |
| `assets_pack_url` | 空 | 离线图片包直链 |

## 开发

```bash
python scripts/build_data.py     # 抓取站点数据 → data/、assets/mini、dist/assets-full.zip
python scripts/selftest.py       # 核心逻辑自检（索引、解析、模板）
python scripts/stub_test.py      # 用桩模拟 AstrBot，跑通全部指令链路
python scripts/preview_cards.py  # 用本机 Chrome 渲染 4 张卡片预览
python scripts/package.py        # 打包发布 zip 并检查 16MB 限制
```

目录结构：

```
main.py                 # 指令入口、渲染、订阅交互
core/index.py           # 索引与搜索（精确/前缀/拼音/模糊）
core/parser.py          # ap 指令解析
core/aliasbook.py       # 模块名、动作词、昵称别名表
core/wiki.py            # 站点数据访问 + 缓存
core/render.py          # 卡片数据 → 模板 / 文本兜底
core/scheduler.py       # 刷新与价格订阅
core/assets.py          # 在线/内置/离线包图片解析
templates/*.html        # Jinja2 卡片模板
data/index.json         # 随包索引
```

## 交流反馈

QQ 交流反馈群：**132416319**。使用问题、功能建议、数据纠错都欢迎来群里聊。

## 免责声明

非官方工具，与《蓝色星原：旅谣》开发/运营方无关。游戏文本、立绘与图标版权归原权利方所有，数据与图片均来自 promilia.wiki 的公开页面。请勿用于商业用途。

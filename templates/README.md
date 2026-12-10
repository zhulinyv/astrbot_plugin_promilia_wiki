# templates/ 变量契约

AstrBot `self.html_render(tmpl_str, data, options)` → Playwright 截图（视口宽 800，卡片固定 720 居中）。
所有模板只输出一个根 `<div class="wk">`，样式内联，无 JS / 无外部字体，深色主题（#0f1420~#161d2b + #6fd3ff/#3aa0ff + #ffd479）。
渲染用 `StrictUndefined`：**下面带 * 的键必须存在**（哪怕值是空串 / 空数组），其余键缺失或为空时自动隐藏该元素。

| 模板 | 必填变量 | 结构 |
|---|---|---|
| `help.html` | `title*` `groups*` | `subtitle` `version` `prefix`；`groups[] = {name*, desc, icon, commands[]}`，`commands[] = {cmd*, desc}`，**模板只取前 3 条** |
| `detail.html` | `title*` `module_name*` `footer*` | `subtitle` `image` `tags[]` `attrs[{label,value}]` `sections[]` `qrcode`；`sections[]` 二选一：`{title*, rows[{name,desc,extra}]}` 或 `{title*, text}` |
| `list.html` | `title*` `groups*` | `subtitle` `footer`；`groups[] = {name*, items[]}`，`items[] = {name*, sub, img, id}`，模板 3 列 / 每组自带头计数 |
| `shop.html` | `title*` `tabs*` | `subtitle` `footer`；`tabs[] = {name*, items[]}`，`items[] = {name*, shop, price, stock, img}`；`next = {daily,weekly,monthly}` 三个键都给（空串即隐藏该段） |

## 主程序注意事项

1. **图片**：`img` / `image` / `icon` / `qrcode` 一律传完整 URL（`https://promilia.wiki/...` 或 `file:///D:/.../x.webp`），模板不会拼域名；`image.url` 记得自行补 `https://promilia.wiki` 前缀。
2. **`items` 键名**：Jinja 里 `dict.items` 是内置方法，模板已改用 `g['items']` 下标取值，**但键名必须叫 `items`**，写成 `list`/`entries` 会渲染失败。`help.html` 用 `commands` 不受影响。
3. **detail 高度**：模板不截断 `sections`，行数过多会让截图超过 2400px，请在程序侧限制 total rows ≤ 12；超长正文建议先截 200 字。
4. **list 分组**：模板按 `groups[]` 顺序渲染，不做自动分组/排序，稀有度、元素等分桶请在程序侧完成（建议每组 ≤ 18 条，超过拆成多次）。
5. **shop 分组**：同样按 `tabs[]` 给定顺序渲染（建议 每日 → 每周 → 每月），`price` 是成品字符串（"10 硬币"），库存 `stock` 传纯数字或空串。
6. **空白与空数组**：`groups`/`tabs`/`sections` 传 `[]` 只会留下标题和页脚，不会报错；但**别传 `None`**，`None` 会触发 `TypeError`。
7. `_preview/` 是自检产物（`render.py` + 假数据 HTML + Chrome 截图），可整目录删除，不影响插件运行。

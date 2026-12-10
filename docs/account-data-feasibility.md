# 蓝色星原小助手（Android）账号数据获取方式与复刻可行性

> 分析对象：`base.apk`（7.8 MB，`com.bluestar.gachaanalyzer` v0.1.16，Tauri v2）。
> 解包产物在 `_apk2/`：`libapp_lib.so`（5.1 MB）、`tauri.conf.json`、`web/assets/index-Cs1EqU32.js`（从 so 内 offset `0x7BEC2–0xE5F72` 的 brotli 流解出 1.56 MB 前端，Vue 3 + openapi-ts 客户端 + javascript-obfuscator）、`strings.txt`（还原字符串表 10160 条）、`web_flat2.js`（回填字符串后的可读版）。
> 未取到：`index-*.css` 与 `index.html`——so 中只有路径字符串，其后 7 KB 数据不是合法 brotli（保护构建可能另行加密/剔除），页面结构由 JS 内的 VNode 构建，对结论无影响。

## 一、结论速览

| 问题 | 结论 |
| --- | --- |
| 数据获取方式 | **本地抓包 + 主动注入**：App 起本地 TUN（`libhev-socks5-tunnel.so`）接管游戏流量，自己实现 KCP + gate 握手密钥派生 + AES-GCM 帧解密，然后在会话中**注入"抽卡历史查询"**并解析回包。不是调用任何官方 HTTP API |
| 数据范围 | **只有抽卡历史**（batch/draw/pool/reward）。背包、商店、角色、货币一概没有，那些只有 PC 端「星图桌面版」才采 |
| `zzz.sanyueqi.cn` | 纯图片 CDN（`/assets/lsxy/image/img/...` 元素图标、阵营图、星级图、小程序/公众号二维码），无任何接口 |
| 服务端代登录/代查 | **不存在**。网上只有 wiki 自家账号体系（`/api/auth/*`、`/api/link/device/redeem`、`/api/link/gacha/sync/*`），用于把本机采集结果同步到站点，不代碰游戏 |
| 能否在 QQ 插件里复刻抓包 | 技术上可行但工程与合规成本极高，**不推荐** |

## 二、抓包链路（从 Rust 符号还原）

`exe/src-tauri/src/` 下的模块名直接暴露了架构：`protocol.rs`、`gate_crypto.rs`、`relay.rs`、`session.rs`、`exporter.rs`，另有 JNI `Java_com_bluestar_capture_NativeDecoder_native{Init,Tick,Accept,Close,Cancel,Document}`。

1. **TUN 接管**：Android VpnService + `hev-socks5-tunnel`，把游戏 UDP 流量导向本地 relay（诊断串里有 `android-vpn-same-session-relay`、`selected_flow`）。
2. **KCP 重组**：内置 `ikcp.c`，字符串 `invalid KCP datagram envelope`、`invalid or oversized LZ4 message`。
3. **gate 握手**：`manjuu/gate-handshake/v3` → `manjuu/gate/v3/c2s|s2c`；`gate_crypto.rs` 用 `ring` 的 HMAC-SHA256 派生会话密钥（`gate key derivation failed`），帧用 AES-GCM（`ring/aead/aes_gcm`，`Nonce:`），并校验官方公钥（`invalid official public key`、`unsupported official key negotiation`）。
4. **会话移植**：relay 把自己伪装成同一 session（`same-official-session-relay`），状态机为 `logging_in → logged_in → account_identified → observed_login → negotiated_conv`。
5. **主动查询**：不是被动旁听，而是**工具生成的历史查询**（`tool_generated_history_queries`、`generated_queries`、`history query limit reached`、`history channel is busy`），按游标翻页把抽卡历史拉全；完整性自证字段包括 `game_ui_automation_used`、`independent_game_login_used`、`nonzero_cursor_exercised`、`reported complete but a category is unfinished`。
6. **字段提取**：`gacha_type / pool_id / pool_name / item_type / item_id / rarity_raw / stars / gacha_time_raw / batch_count / draw_count / reward_items / reward_index`。

账号身份校验在前端：`format === "lsxy-gacha" && schema_version === 1`，`uid_format === "display-v1"`，且 `uid === (global_zone_id << 32) | player_id`，否则报「游戏 UID 校验失败」。导出文件名为 `蓝色星原账号数据.json`。

## 三、两种 JSON 别混用

- **App 自己导出的是 `lsxy-gacha`**：`{format,schema_version,exported_at,account{uid,uid_format,server_id,time_zone_raw,player_id,global_zone_id,verified_from_current_official_session},completeness,categories[],records[]}` —— 只有抽卡。
- **wiki 导入协议是 `yoyo-data`**：分区为顶层 `account/characters/items/gacha` + 可选 `promilia.*`（shops/inventory/currencies/handbook/weekly/coverage/...，revision 3 还含 trade、homeProduction、gameMap 等）。两者之间需要转换，转换发生在服务端同步接口里，App 本地并不生成 `yoyo-data`。

## 四、AstrBot 插件场景的方案排序

| 排序 | 方案 | 工作量 | 限制 |
| --- | --- | --- | --- |
| ✅ 推荐 | 用户自己在电脑跑「星图桌面版」或手机的官方小助手导出 JSON → 上传文件给机器人 → 插件解析 + 缓存 + 出图/统计 | 插件侧 1–3 人日（解析、校验、加解密无关、SQLite 缓存、按 UID 覆盖合并） | 需要用户装第三方客户端；需支持两种格式（`yoyo-data` 为主，`lsxy-gacha` 兼容）；数据只能靠用户主动给 |
| ⚠️ 次选 | 只做 `yoyo-data` 的只读渲染：解析 gacha/characters/inventory，给保底进度、抽卡统计、养成清单 | 1–2 人日 | 同上，且拿不到实时数据 |
| ❌ 不推荐 | 插件侧复刻抓包（在 PC/服务器做 TUN + KCP + gate 密钥派生 + 注入查询） | 3 人月起，且需逆向持续跟进版本 | 必须与游戏同机运行、需管理员/TUN 权限、需真实登录态；协议一改就全线失效；等于替玩家做中间人，违反用户协议、有封号与法律风险，不适合作为公开插件 |

**风险提示**：抓包解密游戏私有协议、注入服务器会话，通常被用户协议明令禁止，存在封号风险；在插件中分发此类实现还可能触及「提供侵入、非法控制计算机信息系统程序」的合规红线。推荐方案只解析用户主动导出的本地文件，风险最低。

**公开 API**：官方没有战绩查询 API；wiki 的 `/api/link/gacha/{id}/snapshot` 需账号登录 + 设备关联码（`/api/link/device/redeem`，8 位码），属于他人私有接口，不建议插件依赖。

## 附录 A：最小可用 `data.json`（`yoyo-data`，必需项）

```json
{
  "format": "yoyo-data",
  "schema_version": 1,
  "exported_at": "2026-12-10T12:00:00+08:00",
  "account": { "uid": "999999999999999999999999", "nickname": "示例", "level": 60 },
  "characters": [ { "id": "1001", "level": 80, "exp": 0, "rank": 6 } ],
  "items": [],
  "gacha": [
    { "record_id": "1000000000000000001", "pool_id": 101,
      "reward_index": 9, "gacha_time_raw": 1765000000,
      "item_type": 1, "item_id": 2002 }
  ]
}
```

必需：`format`、`schema_version`（固定 1）、`account.uid`（1–24 位十进制字符串，不得全零）、`characters`、`items`、`gacha`（空数组合法）。
可选：`account.nickname/level/home_level`、`exported_at`、`resource_version`、`promilia`（一旦出现，`promilia.schema_version/coverage/shops/inventory/currencies/handbook` 五个都必填）。
`gacha` 去重键为 `pool_id + record_id + reward_index`；`reward_index` 十连内按 9→0 排列。

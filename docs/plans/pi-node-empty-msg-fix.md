# pi-vibe-coding 空助手气泡 + 错误可见性修复说明（1.4.0 上线后 UI 瑕疵）

> 背景：pi-vibe-coding 1.4.0（工具块弹窗化 + 模型显示 + 错误回合判失败 + transcript 落盘）上线。
> 冒烟执行 exec-2152（模型 429 配额耗尽）暴露 UI 瑕疵：pi 在 API 报错时会产出 `text` 为空且无
> `tools` 的 assistant 条目，聊天弹窗渲染成空白气泡、迷你预览显示成 `[工具调用]` 占位文案。
> 本批只改 `nodes/pi-vibe-coding/ui/src/widget.js`（重建 bundle），**不动 main.py**（错误字段已现成，
> 见 §2），不 import 节点、不 commit、不 push。

## 1. 改动清单（带行号，均在 nodes/pi-vibe-coding/ui/src/widget.js）

| 位置 | 改动 |
|---|---|
| 474-480 `isEmptyAssistant()`（新增） | 空助手条目判定：`role === 'assistant'` 且 `String(text).trim() === ''` 且 `tools` 为空/缺失 |
| 483-497 `errorInfo()`（新增） | 错误回合判定：运行期取 `live.error`（桥快照的 `error` 字段）；回放态取 `outputs.status`（`error`/`timeout`/`failed`）+ `outputs.conclusion` 的 `pi 回合失败:` 前缀，抽取第一行摘要 |
| 499-515 `errorBanner()`（新增） | 红色调错误提示条（单行可折行：`white-space:pre-wrap` + `word-break:break-word`） |
| 797（`renderMini` 循环内） | 空助手条目 `continue` 跳过，不再产出迷你气泡 |
| 800-804（`renderMini` assistant 分支） | 移除 `text || '[工具调用]'` 兜底占位——空条目已在循环入口跳过，此兜底成为死代码 |
| 1110-1111（`renderModalMessages` 顶部） | 消息列表清空后、渲染消息前，先 `errorInfo()` → 有错误则 `msgListEl.append(errorBanner(...))` |
| 1127（`renderModalMessages` 循环内） | 空助手条目 `continue` 跳过，不再产出空白气泡 |

## 2. 错误字段复用确认（main.py 无需改）

- 桥快照 `State.snapshot()`（main.py:314）已带 `"error": self.error`——`State.error` 覆盖三来源：
  pi 回合失败（`maybe_auto_finish` 里 `state.error = f"pi 回合失败: {summary}"`）、
  崩溃（`pi 进程退出 (exit=N)`）、超时（`超时 (Ns)`）。运行期直接复用，无需新增。
- 回放态 outputs 无独立 `error` 字段，但 `status` 已是 `success`/`error`/`timeout`，
  且 `conclusion`/`summary` 在 pi 回合失败时带 `pi 回合失败: <汇总>` 前缀——按需求
  「回放态用 `outputs.status` + `outputs.conclusion` 前缀判断」，不重复存第二份，故不新增字段。

## 3. `[工具调用]` 占位来源定位

- 唯一出处：`renderMini` 的 assistant 分支 `miniBubble(text || '[工具调用]', ...)`（原 755 行）。
  `text` = 正文 + 工具名列表；当正文为空且无工具时两者皆空，命中 `|| '[工具调用]'` 兜底。
- 修复后：空条目在循环入口被 `isEmptyAssistant` 跳过，且兜底已删除，空条目不再产出任何占位文字。

## 4. 自检输出

```
$ python3 nodes/pi-vibe-coding/ui/build.py
built .../nodes/pi-vibe-coding/ui/node-widget.js (124892 bytes)

$ python3 -m py_compile nodes/pi-vibe-coding/main.py
（无输出 = 通过）

$ node --check nodes/pi-vibe-coding/ui/src/widget.js
（无输出 = 通过）

grep 关键字（src）：
474:  function isEmptyAssistant(m) {
483:  function errorInfo() {
499:  function errorBanner(text) {
797:      if (isEmptyAssistant(m)) continue
1110:    const err = errorInfo()
1111:    if (err.has) msgListEl.append(errorBanner(err.text))
1127:      if (isEmptyAssistant(m)) continue

grep 关键字（bundle node-widget.js）：
isEmptyAssistant ×3 / errorInfo ×2 / errorBanner ×2

grep '[工具调用]'（src + bundle）：无残留

$ python3 nodes/pi-vibe-coding/mock.py
（flowx-yaml 输出合法，status=success，字段同 1.4.0）
```

## 5. 回归面（零改动项）

工具块单行摘要 + openToolDetail 弹窗、🧠 模型行、🌿/🔑 行、回放降级提示、`<details>` 未重新引入、
结论区、工具统计徽章——全部保持现状。

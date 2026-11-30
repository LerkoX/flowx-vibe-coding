# pi-vibe-coding 画布组件「工具调用块 → 弹窗」改造前调研报告

> 调查性质：**只读探查**，未修改任何业务代码。
> 需求原话：「类似 bash 这种调用在聊天框中显示块之后不需要再显示一个展开的具体执行内容的框，
> 可以点击显示块之后再弹出一个弹窗。」
> 结论：现状为「聊天弹窗内 `<details>` 折叠块，点击 summary 后**内联展开**（最高 180px 滚动框）」；
> 仓库已有两套成熟的自建 div+遮罩 modal 基础设施可直接复用，改造规模约 **±90 行（widget.js 单文件）**。

---

## 1. 工具调用在聊天流里的渲染实现

### 1.1 渲染函数与行号（`nodes/pi-vibe-coding/ui/src/widget.js`，共 965 行）

| 函数 | 行号 | 职责 |
|---|---|---|
| `renderModalMessages()` | **widget.js:853-919** | 聊天弹窗消息列表全量重渲（user/assistant/tool/system 四类气泡 + busy 指示） |
| `openModal()` | widget.js:694-766 | 打开「执行详情」聊天弹窗（遮罩 + dialog） |
| `bubble()` | widget.js:803-816 | 通用聊天气泡 row 包装 |
| `renderMarkdown()` | widget.js:824-851 | marked GFM + DOMPurify 渲染（仅用于 user/assistant 文本，**工具块不用**） |
| `renderMini()` | widget.js:660-692 | 卡片上的迷你预览（最近 4 条，微缩气泡，`role==='tool'` 只出 `✓/✗ name` 一行） |
| `messages()` | widget.js:428-430 | 数据源选择：桥增量消息（running）优先，否则 `outputs.transcript` 回放 |

工具相关渲染分两处（都在 `renderModalMessages` 内）：

**① assistant 气泡内的工具 chips（发起侧摘要）** — widget.js:872-883：

```js
for (const t of m.tools || []) {
  const chip = document.createElement('div')
  chip.style.cssText = [
    'margin-top:5px', 'font-size:10px', 'color:var(--nw-text-dim, rgba(255,255,255,0.5))',
    'background:var(--nw-input-bg, rgba(255,255,255,0.06))', 'border-radius:5px', 'padding:2px 7px',
    'font-family:ui-monospace,monospace', 'overflow:hidden',
    'text-overflow:ellipsis', 'white-space:nowrap',
  ].join(';')
  chip.textContent = `🔧 ${t.name} ${t.args || ''}`
  chip.title = t.args || ''
  wrap.append(chip)
}
```

单行、nowrap + ellipsis，**无 click 处理**，只有 `title` 原生悬停提示（widget.js:880-881）。

**② tool 结果块（执行侧，用户抱怨的对象）** — widget.js:884-902：

```js
} else if (m.role === 'tool') {
  const det = document.createElement('details')
  det.style.cssText = 'max-width:82%;font-size:11px'
  const sum = document.createElement('summary')
  sum.style.cssText = `cursor:pointer;color:${m.isError ? 'var(--status-error, #fb7185)' : 'var(--nw-text-faint, rgba(255,255,255,0.4))'};font-family:ui-monospace,monospace`
  sum.textContent = `${m.isError ? '✗' : '✓'} ${m.name || 'tool'}`
  const body = document.createElement('pre')
  body.style.cssText = [
    'margin:4px 0 0', 'padding:6px 8px', 'background:var(--nw-media-bg, rgba(0,0,0,0.3))', 'border-radius:6px',
    'font-size:10px', 'white-space:pre-wrap', 'word-break:break-all',
    'color:var(--nw-text-dim, rgba(255,255,255,0.55))', 'max-height:180px', 'overflow:auto',
  ].join(';')
  body.textContent = `${m.args ? m.args + '\n---\n' : ''}${m.text || ''}`
  det.append(sum, body)
  const row = document.createElement('div')
  row.style.cssText = 'display:flex;justify-content:flex-start'
  row.append(det)
  msgListEl.append(row)
}
```

### 1.2 transcript 条目数据结构（role 三类相关）

由 `nodes/pi-vibe-coding/main.py` 的 `State.add()`（**main.py:189-210**）生成：

| 字段 | 类型 | 说明 | 截断上限 |
|---|---|---|---|
| `i` | int | 全局递增下标（桥增量同步游标） | — |
| `role` | str | `user` / `assistant` / `tool` / `system` | — |
| `text` | str | 消息文本；tool 条目=**输出预览** | `MAX_MSG_CHARS=5000`（main.py:41，`trunc()` main.py:130） |
| `ts` | int | 毫秒时间戳（**tool 条目=执行结束时刻**） | — |
| `name` | str | 仅 tool：工具名（`bash`/`read`/…） | — |
| `args` | str | 仅 tool：入参 JSON 串 | **300 字符**（main.py:200） |
| `isError` | bool | 仅 tool 失败时为 true | — |
| `tools` | array | 仅 assistant：`[{name, args}]` 发起侧摘要 | args 同 300 字符 |

assistant 的 `tools` 由 `tool_calls_of()`（main.py:154-163）从 pi 消息 content 数组的 `type==='toolCall'` 项提取。

**关键缺口：没有耗时（duration）字段。** `tool_execution_start`（main.py:448-453）只把 `{name, args}` 放进 `_pending_tools`，**未记录开始时间戳**；`tool_execution_end`（main.py:454-465）弹出 pending 后调 `state.add("tool", preview, ...)`，`ts` 是结束时刻。要显示耗时必须改 main.py（见 §5.5）。

### 1.3 main.py 侧生成/推送链路

- **实时（running）**：pi `--mode rpc` 事件流 → `handle_event()`（main.py:416）→ `State.add()` 入环形缓冲（`MAX_MESSAGES=1000`）→ 本机 HTTP 桥 `ThreadingHTTPServer`（main.py:382 附近启动，日志打印 `VIBE_BRIDGE url=… token=…`）→ 组件轮询 `GET /state?since=<i>`（widget.js:513-515 `pollState`，1.5s 一次，widget.js:493）→ `renderModalMessages()` 全量重渲（widget.js:527）。
- **回放（非 running）**：`emit_outputs()`（main.py:481）把 `state.messages[-100:]` 序列化进 `outputs.transcript`（`OUT_MSGS=100` / `OUT_CHARS=400_000`，main.py:44-45）→ 组件 `outputMessages()`（widget.js:420-426）JSON.parse 回放。**两条链路产出的字段结构完全一致**（mock.py:20-25 的假 transcript 同构，可用于 UI 预览验证）。
- 输出声明见 flowx.json:130-136（`transcript` output）。

---

## 2. 当前「展开的具体执行内容」是怎么渲染的

**现状 = 原生 `<details>/<summary>` 折叠块 + 内联展开**（不是始终展开，也不是弹窗）：

- 默认**折叠**态：只显示 summary 一行 `✓ bash`（widget.js:888-890，状态色 + 等宽字体）。
- 点击 summary → 原生 `<details>` toggle 展开内联 `<pre>`（widget.js:891-897）：
  内容 = `args + '\n---\n' + 输出预览`，**纯文本**（`textContent`，不走 marked），
  `max-height:180px; overflow:auto` 内部滚动，`white-space:pre-wrap; word-break:break-all`。
- **没有任何自定义 click 处理**：展开/收起完全依赖浏览器原生 details 行为；
  也**没有 ESC 键、没有关闭按钮**——收起只能再点一次 summary。
- assistant 侧 chips（§1.1①）不可点击，只能靠 `title` 悬停看截断的 args。

即：用户看到的「显示块之后的展开框」= 点击 summary 后**在聊天流内**撑开的 180px 高
`<pre>` 块；一次 bash 调用在聊天流里实际出现两块内容（assistant 气泡内的 `🔧 bash {…}`
单行 chip + 后随的 `✓ bash` details 块），后者展开后纵向占用大、连续多个工具块时视觉密度高。

`<details>` 样式只有 WIDGET_CSS 里一行 `.vibe-md summary{cursor:pointer}`（widget.js:70，
且该类名仅作用于 markdown 容器，工具块的 summary 实际用的是内联 style）。

---

## 3. 现有 modal / 弹窗基础设施（可复用）

**有两套现成弹窗，均为「自建 div + 遮罩，append 到 document.body」，不用原生 `<dialog>`，不用 shadow DOM。**

### 3.1 任务编辑弹窗 `openTaskEditor()`（widget.js:240-334）

- 单例守卫：`if (taskModalEl) return`（widget.js:241）；关闭即 `taskModalEl = null; overlay.remove()`（widget.js:249）。
- 遮罩：`position:fixed; inset:0; background:rgba(0,0,0,0.65); z-index:10000`（widget.js:245-248）。
- 点击遮罩空白处关闭：`overlay.onclick = (e) => { if (e.target === overlay) close() }`（widget.js:250）。
- dialog：`width:min(680px,92vw); max-height:min(560px,86vh); background:#0f172a; border-radius:14px;
  flex column（head/body/foot）`（widget.js:252-261）。
- 头部 ✕ 按钮（widget.js:273-275）、底部 取消/保存/关闭 按钮（widget.js:306-326）。

### 3.2 聊天详情弹窗 `openModal()`（widget.js:694-766）

- 同款结构：遮罩 `z-index:9999`（widget.js:697-701），dialog `width:min(760px,92vw); height:min(600px,86vh)`（widget.js:704-711），头部含状态点/标题/✕（widget.js:740-744），`document.body.append(overlay)`（widget.js:760），单例 `modalEl`（widget.js:761）。
- 关闭：`closeModal()`（widget.js:799-801）同时清 `modalEl/msgListEl/modalMetaEl` 三个引用。
- 生命周期兜底：`unmount()`（widget.js:955-963）会 `closeModal()` + 移除 taskModalEl —— **新增弹窗必须在 unmount 里同步清理**。

### 3.3 样式组织方式

- 全部**内联 `style.cssText` 字符串拼接**，无 class（唯一例外：markdown 容器 `.vibe-md`，
  由一次性注入的 `<style id="vibe-widget-style">` 提供，widget.js:108-112 + WIDGET_CSS widget.js:46-71）。
- 按钮统一样式经 `btnStyle(bg)` 工厂（widget.js:792-798）。
- 主题变量 `var(--nw-*/--status-*)` + 深色兜底值；弹窗底色硬编码 `#0f172a`（功能性深色，刻意保留）。

### 3.4 复用建议

新「工具详情弹窗」直接照抄 3.1/3.2 模板即可：overlay+dialog+head+body 四件套、
单例变量守卫、遮罩点击关闭、✕ 按钮、`unmount()` 清理，全部模式现成。
**z-index 建议取 10001**（需盖在聊天弹窗 9999 与任务弹窗 10000 之上，因为工具块点击发生在聊天弹窗内部）。

---

## 4. 点击交互现状

| 对象 | click | hover | 备注 |
|---|---|---|---|
| tool 结果块 summary | 原生 details toggle（**无 JS handler**） | `cursor:pointer`（widget.js:889） | 唯一的"点击展开"路径 |
| assistant 工具 chip | ❌ 无 | 原生 `title`（args 原文，widget.js:881） | 单行 ellipsis |
| 迷你聊天预览 | 整块点击 → `openModal()`（widget.js:388） | `cursor:pointer` | — |
| 任务参数预览 | 点击 → `openTaskEditor()`（widget.js:215） | `cursor:pointer` + title | — |

- **无任何 keydown/ESC 处理**（全文件 grep 无 `keydown/Escape`）——两个现有弹窗都只支持
  遮罩点击 + ✕ 按钮两种关闭方式。
- **画布缩放不影响弹窗**：overlay append 到 `document.body`（widget.js:332/760），脱离画布
  transform 上下文，`position:fixed` 以视口定位——已由两个现役弹窗验证。
- **窄宽度**：节点卡片 `ui.width=680`（flowx.json:144），`ui.height=-1` 自适应；弹窗 dialog 用
  `min(760px,92vw)` 自适应窄视口；工具块 `max-width:82%`；展开的 `<pre>` 内部滚动，
  窄屏（手机）下交互可用但 180px 限高 + `word-break:break-all` 的长输出可读性一般——
  弹窗化后反而改善（更大的滚动区）。

---

## 5. 改造方案（建议，未实施）

### 5.1 改动点清单（全部在 `nodes/pi-vibe-coding/ui/src/widget.js`）

| # | 位置 | 改动 |
|---|---|---|
| A | **widget.js:884-902**（`renderModalMessages` 的 `m.role==='tool'` 分支） | 删除 `<details>/<summary>/<pre>` 三件套，改为单个可点击摘要行 div：`✓/✗ <name> · <args 一行截断>` + 右侧 `▸` 指示，`cursor:pointer` + hover 高亮（`background` 过渡），`onclick = () => openToolDetail(m)` |
| B | **widget.js:802 附近**（`closeModal` 之后、`bubble` 之前插入） | 新增 `openToolDetail(m)` 函数（~60 行）：照 §3.1 模板建 overlay(z-index:10001) + dialog + head(状态色点 + 工具名 + ✕) + body(滚动) |
| C | **widget.js:880-881**（assistant chip，可选） | chip 也可点击：按「下一个 `role==='tool'` 且 name 匹配的条目」查找配对结果开同一弹窗；查不到保持 title 提示。v1 可不做 |
| D | **widget.js:955-963**（`unmount()`） | 追加 `if (toolDetailEl) { toolDetailEl.remove(); toolDetailEl = null }`，并在模块顶部声明 `let toolDetailEl = null`（与 modalEl/taskModalEl 并列，widget.js:92 附近） |
| E | （可选）ESC 关闭 | `openToolDetail` 内 `document.addEventListener('keydown', escHandler)`，close 时 `removeEventListener`；顺带可给两个旧弹窗补 ESC |

### 5.2 摘要块展示内容（聊天流内，单行）

`✓ bash · ls src/auth ⏱ 1.2s ▸`

- 状态图标 `✓/✗` 沿用现配色（widget.js:889 的 `--status-error`/`--nw-text-faint`）；
- 工具名等宽字体；
- args 摘要：`m.args` 截前 ~60 字符（超长 ellipsis；bash 可 JSON.parse 后取 `command` 字段更干净，失败回退原文）；
- 耗时：**v1 无数据可显示（§1.2）**——要么省略，要么先做 main.py 侧补记（§5.5）；
- `▸` 暗示可点开。

### 5.3 弹窗内渲染（`openToolDetail(m)`）

- 结构：head（状态色点 + `工具名 · 执行结果` + ✕）+ body（`flex:1; overflow-y:auto`，外层滚动而非 180px 内滚）。
- **入参区**：`<pre>` 等宽 + pre-wrap；可尝试 `JSON.parse(m.args)` 后 `JSON.stringify(obj, null, 2)` 美化，失败原文。
- **输出区**：`<pre>` 纯文本 pre-wrap（**不建议走 marked**——工具输出是原始日志/文件内容，
  markdown 渲染会把缩进、`#`、反引号等误解析；现 `<details>` 也是纯文本，行为保持一致）。
- 长内容：body 整体滚动（`overflow-y:auto`，弹窗 `max-height:min(600px,86vh)` 沿用）；
  顶部 sticky 分隔标签「入参 / 输出」。
- 截断提示：args 已被 main.py 截到 300 字符、输出预览截到 500 字符（§1.2），
  弹窗底部可加一行淡色说明「内容经截断（args≤300 / 输出≤500 字符）」。
  若要真正"完整内容"，需同时改 main.py 的截断上限（§5.5），桥与 outputs 体积随之增长，属独立决策。
- 关闭方式：遮罩点击（`e.target === overlay`）+ ✕ 按钮 + （可选）ESC。
- 单例：`toolDetailEl`；重复点击别的块 = 先关旧的再开新的（或直接复用 DOM 改内容，取简单前者）。

### 5.4 兼容性注意

1. **历史 transcript 回放**：回放数据（outputs.transcript）与实时数据同构（§1.3），
   `openToolDetail` 只读 `m.name/args/text/isError/ts`，字段全部可选容忍（`|| ''`）——
   旧数据无耗时字段时显示 `—`，无需迁移。
2. **轮询重渲 vs 弹窗**：`renderModalMessages` 每 1.5s 全量重建消息列表（widget.js:527/856），
   点击闭包捕获的是当轮 entry 对象 `m`；弹窗打开期间列表重渲不影响已开弹窗（持有旧引用快照）。
   若希望弹窗随实时更新，可在 close 前按 `m.i` 回查最新条目（可选优化，v1 不必）。
3. **连续多工具块的视觉密度**：折叠行改成单行摘要后密度进一步降低（现在折叠态也只一行，
   但展开态占 180px）；多块并列时 gap 8px（widget.js:763 列表 gap）不变。
4. **弹窗层级与画布缩放**：z-index 10001 > 任务弹窗 10000 > 聊天弹窗 9999；overlay 挂
   `document.body` 脱离画布 transform（§4 已验证模式）。
5. **嵌套关闭语义**：工具详情弹窗打开时点遮罩只关工具弹窗（`e.target === overlay` 判定），
   聊天弹窗在其下方保持打开——与任务编辑弹窗嵌在卡片上的现有行为一致。
6. **`<details>` 移除后无回归面**：`.vibe-md summary{cursor:pointer}`（widget.js:70）是
   markdown 内容选择器，与工具块无关，保留即可。
7. **mock 预览**：mock.py:20-25 自带 `role:'tool'` 条目（bash + 输出），flowx.json:138-141
   mock 已启用——不跑 pi 也能在 Studio 里预览新 UI。

### 5.5 可选的 main.py 增强（耗时字段）

- `tool_execution_start`（main.py:448-453）：pending dict 增加 `"t0": time.time()`；
- `tool_execution_end`（main.py:454-465）：`duration_ms = int((time.time()-t0)*1000)`，
  传入 `state.add(..., duration=duration_ms)`；
- `State.add`（main.py:189-204）：`entry["durationMs"] = duration_ms`（可选字段）。
  共 ~4 行；旧回放数据无此字段，UI 显示 `—`。桥 `/state` 与 outputs.transcript 自动携带，无需改桥。

### 5.6 改动规模估算

| 项 | 规模 |
|---|---|
| widget.js A（重写 tool 分支） | -19 行 / +12 行 |
| widget.js B（openToolDetail 新函数） | +60~80 行 |
| widget.js D（unmount/变量声明） | +3 行 |
| widget.js E（可选 ESC） | +10 行 |
| main.py 耗时字段（可选） | +4~6 行 |
| **合计** | **净 +60~90 行，单文件（widget.js）为主，约 1~2 小时开发+验证** |

---

## 6. 构建与验证命令（ui/build.py）

- **构建脚本**：`nodes/pi-vibe-coding/ui/build.py` —— 把 `vendor/marked.esm.js`（ESM，剥 export 改 return）
  与 `vendor/purify.min.js`（UMD 假 module 包装）拼在 `src/widget.js` 之前，
  产出**单文件 ESM** `ui/node-widget.js`（build.py 头部注释与 `main()`，build.py:1-11 / 40-57）。
- **命令**（build.py 用 `HERE` 相对定位，任意 cwd 均可）：

```bash
python3 nodes/pi-vibe-coding/ui/build.py
# 验证产物已更新（体积打印 built … bytes）
```

- ⚠️ 注意：本仓 `_tools/build-widget.py` 是**另一套** widget 约定（`_common/widget-base.js` +
  `ui/widget-def.js`），pi-vibe-coding **没有 widget-def.js**，会被 `build-widget.py` 跳过
  （build-widget.py:17-20），**必须用节点自带的 `ui/build.py`**。
- **部署生效**（按仓库部署纪律，改 UI 后必须重新 import 触发上传 + updatedAt 缓存破坏）：

```bash
flowx-studio node import --type folder --path nodes/pi-vibe-coding --overwrite
# 画布 F5 刷新（widget bundle 经 GET /api/v1/nodes/{id}/ui/{entry}?v={updatedAt} 加载，
# import 后 updatedAt 变化即破坏缓存）
```

- **快速预览**（不跑 pi）：flowx.json:138-141 mock 已启用，mock.py 产出含 bash 工具条目的
  transcript，可在 Studio 预览新交互。
- 回归自检点：① 折叠摘要单行显示 ② 点击开弹窗、遮罩/✕ 关闭 ③ assistant markdown 渲染不受影响
  ④ unmount（切换执行/回放）无弹窗残留 ⑤ 回放态（历史执行）同样可点开。

---

## 7. 附：数据流一图流

```
pi rpc 事件流 (tool_execution_start/end, message_end)
  └→ main.py handle_event() [main.py:416]
       ├→ State.add("tool", preview, name, args, isError) [main.py:189, 465]
       │    entry = {i, role:'tool', text(≤500), ts, name, args(≤300), isError}
       ├→ 实时: HTTP 桥 GET /state?since= → widget pollState() [widget.js:513] 
       │        → renderModalMessages() [widget.js:853] → <details> 内联展开 [widget.js:884-902]
       └→ 回放: emit_outputs() [main.py:481] → outputs.transcript [flowx.json:130]
                → outputMessages() [widget.js:420] → 同一渲染函数
```

改造 = 把渲染末端的 `<details>`（widget.js:884-902）换成「单行摘要 + openToolDetail(m) 弹窗」，
数据链路零改动；耗时字段为可选的 main.py 增强。

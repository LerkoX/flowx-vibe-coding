# pi-vibe-coding 回放态恢复对话 —— 实施报告（1.5.0）

> 任务：运行结束后（回放态）也能看到完整对话，且**不得**把 transcript 塞回 outputs / 执行日志。
> 实施：`nodes/pi-vibe-coding/ui/src/widget.js` 单文件改动（+ flowx.json 版本/描述 + bundle 重建）。
> 本报告所有结果均为本机真实执行输出（Studio `127.0.0.1:8080`，2026-12-01）。

---

## 1. TL;DR

1.4.0 把 transcript 移出 outputs（防 43 万字符单行日志撑爆日志工具），代价是回放态只能看到
「仅运行期可见」提示。1.5.0 在**回放态按需拉取**落盘文件：

```
fetch('/api/v1/media/file?path=' + encodeURIComponent(outputs.transcript_file))
```

同源请求（浏览器自动带 `flowx_token` cookie，**不加** Authorization 头），返回与运行期同构的
JSON 数组 → 直接喂进现有渲染路径（`messages()` → `renderMini()` / `renderModalMessages()` /
`info().total`），工具块单行摘要 + 点击弹窗、模型行、结论、错误条全部照旧。

- 运行期行为**零变化**（`status === 'running'` 时不发起任何 transcript 请求）。
- 日志 / outputs **零增长**（transcript 仍只在落盘文件里）。
- 拉取失败**不静默**：横幅给出原因（HTTP 403/404/401/429 / 解析失败 / 离线），并保留原路径提示 + 「重试」按钮。

---

## 2. 改动点（文件:行号）

### 2.1 `nodes/pi-vibe-coding/ui/src/widget.js`（源码，1249 → 1395 行）

| 行号 | 改动 |
|---|---|
| 31-38 | 文件头 docstring：补 1.5.0 数据通道说明（回放态按需拉取 + 失败降级） |
| 55 | 新增 `const REPLAY_MEDIA_URL = '/api/v1/media/file?path='` |
| 57-61 | 新增模块级缓存 `const replayCache = new Map()`（key = `<execution.id>\|<nodeId>\|<数据源 URL>`，条目 `{ key, messages, state, error }`） |
| 456-494 | `transcriptNotice()` 增强：`state === 'ok'` 时文案改为「对话记录为空」；`state === 'error'` 时追加红色原因行 + 「重试」按钮（`onclick` 里 `stopPropagation` 后 `replayRetry()`） |
| 496-502 | 新增 `replayLoadingNotice()`：`⏳ 加载历史对话…` |
| 504-513 | 新增区块注释：数据源优先级 + 鉴权口径 |
| 515-517 | 新增 `isReplayMode()`：`cur.status !== 'running' && !(bridge && liveMessages.length)` |
| 519-526 | 新增 `replayUrl()`：优先 `props.media.transcript`（方案 A 兼容位），否则 `outputs.transcript_file` → `/api/v1/media/file?path=` |
| 528-532 | 新增 `replayKey()`：`execution.id + nodeId + URL`（nodeId 入 key 避免多节点共用 workdir 时互踢） |
| 534-538 | 新增 `replayEntry()` |
| 540-544 | 新增 `replayState()` → `idle \| loading \| ok \| error` |
| 546-549 | 新增 `replayTotal()`（回放态消息条数） |
| 551-558 | 新增 `replayHttpError(status)`：403/404/401/429 文案映射 |
| 560-567 | 新增 `markReplay()`：写缓存 + 刷新卡片/统计区/弹窗（`destroyed` 后不再碰 DOM） |
| 569-604 | 新增 `async loadReplay(force)`：缓存命中直接返回（loading/ok/error 均不自动重拉）→ 置 loading → `fetch(url, { credentials:'same-origin', headers:{Accept} })` → HTTP/JSON/数组校验 → ok/error |
| 606-611 | 新增 `replayRetry()`：删缓存后 `loadReplay(true)` |
| 613-620 | `messages()`：`bridge && liveMessages`（运行期）> `replayCache ok` > `[]` |
| 670-684 | `info().total`：`live ? live.total : replayTotal()`（回放态也能报条数） |
| 923-950 | `renderMini()` 空态分支：running → 「等待 pi 响应…」/ loading → 「⏳ 加载历史对话…」/ ok → 「💬 对话记录为空」/ 其余 → 原降级文案；路径提示行逻辑不变 |
| 979-1053 | `openModal()` 末尾新增 `loadReplay()`（打开弹窗即确保已拉，缓存命中零请求） |
| 1264-1290 | `renderModalMessages()` 空态分支：loading → `replayLoadingNotice()`，否则 `transcriptNotice()`（含失败原因/重试） |
| 1368-1393 | `syncRunState()` 非 running 分支新增 `loadReplay()` |

### 2.2 `nodes/pi-vibe-coding/flowx.json`

- `version: 1.4.0 → 1.5.0`
- `description`：补一句「1.5.0 起回放态自动读取 transcript 文件（Studio 媒体白名单内）恢复对话…拉取失败回退落盘路径提示并给出原因」，
  并把原「回放态画布显示落盘路径提示」改为「回放态画布据此恢复对话（读取失败才显示落盘路径提示）」。

### 2.3 `nodes/pi-vibe-coding/ui/node-widget.js`

`python3 ui/build.py` 重新构建（132,200 bytes，勿手改）。

### 2.4 未改动

- `main.py`（本次无需新增桥端点；`git diff` 为空）
- `flowx-studio` / `flowx-pixelforge` 任何代码
- 不改 `outputs` 字段、不新增日志行

---

## 3. 数据源优先级

```
messages()
  │
  ├─ 1) bridge && liveMessages.length   ──► 运行期实时流（1.4.0 行为，零变化）
  │                                          （running 时从不发起 transcript 请求）
  ├─ 2) replayCache[key].state === 'ok' ──► 回放态拉取的 transcript（完整对话）
  │      data source 解析顺序：
  │        props.media.transcript   （Studio 媒体通道物化版，探查 §5 方案 A 兼容位，本次只留读取位）
  │          └─► 无 → outputs.transcript_file → /api/v1/media/file?path=<urlencode>
  ├─ 3) state === 'loading'            ──► 「⏳ 加载历史对话…」
  └─ 4) 其余（idle / error / 记录为空） ──► transcriptNotice()（落盘路径 + 失败原因 + 重试）
```

`info().total` 与 `statsLine` 同步跟随：`live.total` → `replayMessages.length` → `null`（隐藏条数）。

`replayCache` 是**模块级** Map（跨 mount 共享），key = `execution.id|nodeId|数据源 URL`：
同一执行同一节点只拉一次（1.6MB 上限），打开弹窗 / 重渲 / 轮询都不重复下载；
失败也缓存（`state='error'`），避免每次重渲都打一次 403，只有「重试」按钮或刷新页面才重拉。

---

## 4. 失败降级矩阵

| 情况 | `state` | 卡片迷你预览 | 弹窗 | 展示原因 |
|---|---|---|---|---|
| 运行中 | — | 实时气泡 | 实时气泡 | — |
| 回放态 · 拉取中 | `loading` | ⏳ 加载历史对话… | ⏳ 加载历史对话… | — |
| 回放态 · 成功 | `ok` | 最近 4 条（含 🔧 工具名） | 完整气泡 + 工具行 ▸ | — |
| 回放态 · 记录为空 `[]` | `ok`(0 条) | 💬 对话记录为空 | 「本次运行的对话记录为空」+ 路径 | — |
| 白名单外目录 | `error` | 💬 实时对话仅运行期可见 | 路径提示 + ⚠️ `HTTP 403 · 该目录不在 Studio 媒体白名单内，无法直读` + 重试 | ✅ |
| 文件不存在 / 已清理 | `error` | 同上 | ⚠️ `HTTP 404 · 记录文件不存在（可能已清理或未落盘）` + 重试 | ✅ |
| 未认证（cookie 缺失/过期） | `error` | 同上 | ⚠️ `HTTP 401 · 未通过 Studio 认证（请刷新页面重新登录）` | ✅ |
| 限流 | `error` | 同上 | ⚠️ `HTTP 429 · 请求过于频繁，请稍后重试` | ✅ |
| 其他 HTTP | `error` | 同上 | ⚠️ `HTTP <code> · Studio 媒体接口返回异常` | ✅ |
| 返回非 JSON / 非数组 / 文件损坏 | `error` | 同上 | ⚠️ `返回内容不是合法 JSON（文件可能损坏）` / `不是对话数组` | ✅ |
| 断网 / Studio 不可达 | `error` | 同上 | ⚠️ `无法连接 Studio（<fetch 错误>）` + 重试 | ✅ |
| `outputs.transcript_file` 为空（写盘失败/无会话） | `idle` | 💬 实时对话仅运行期可见 | 原提示 `（本次运行未落盘…）` | —（无数据源可拉） |

---

## 5. 自检输出（真实执行）

### 5.1 构建 / 编译

```console
$ python3 nodes/pi-vibe-coding/ui/build.py
built .../nodes/pi-vibe-coding/ui/node-widget.js (132200 bytes)

$ python3 -m py_compile nodes/pi-vibe-coding/main.py
（无输出，exit 0）

$ node --check ui/node-widget.js（复制为 .mjs）
bundle syntax OK
```

### 5.2 真实 transcript 文件 + 媒体接口（curl 实测）

真实文件：

```console
$ ls -l .../.flowx/worktrees/flowx__exec-2153__WT/.pi-vibe/transcripts/exec-2153.json
-rw-------. 1 u0_a265 u0_a265 1839 Nov 30 22:23 .../exec-2153.json
```

```console
$ TOK=$(tr -d '\n' < ~/.flowx-studio/auth.token)
$ curl -s -o ... -w "%{http_code}  bytes=%{size_download}  ct=%{content_type}\n" \
    -b "flowx_token=$TOK" \
    "http://127.0.0.1:8080/api/v1/media/file?path=<urlencode 路径>"
200  bytes=1839  ct=application/json          ← 白名单内（cookie 认证，无需 Authorization 头）
```

白名单外（降级分支必要性）：

```console
$ curl -s -b "flowx_token=$TOK" ".../media/file?path=<urlencode ~/.flowx-probe/x.json>"
{"code":403,"message":"path is outside of allowed media roots"}  http=403
```

文件不存在 / 无 cookie：

```console
{"code":404,"message":"file not found"}  http=404     ← 白名单内但不存在的路径
401                                                    ← 不带 cookie
```

当前 media roots（workdir 在此白名单内，故本机回放态可直读）：

```json
{"roots":[".../flowx-e2e-out",".../flowx-output",".../flowx-input",
          ".../workspace/github.com/LerkoX",".../.flowx-studio/media-cache"]}
```

返回体确实是同构 transcript 数组（首条）：

```json
[{"i": 0, "role": "user", "text": "【运行环境】你在自动化流水线节点中无人值守运行…", ...}]
```

### 5.3 组件逻辑端到端（Node + 最小 DOM 桩，喂真实数据）

用一个 ~120 行的最小 DOM 桩 + `fetch` mock 直接跑 `mount()`（脚本在本地临时目录，不入仓库）：

```console
[1] fetch 次数 = 1 | url = /api/v1/media/file?path=%2Fdata%2Fdata%2Fcom.termux%2Ffiles%
[1] 卡片文本 = true | 3 条消息 · 5 次工具调用 · 3 轮          ← info().total 已吃到 replay 数据
[1] 无 Authorization 头 = true                                ← 同源 cookie 认证
[1] mini 显示工具名 = true
[2] update 后 fetch 次数仍为 1                                ← 重渲不重复拉（缓存生效）
[3] 弹窗含完整对话 = true | 工具行 = true                      ← 与运行期同一渲染路径
[4] 403 原因显示 = true | 白名单文案 = true
[4] 保留路径提示 = true
[4] fetch 次数 = 1 (不应因重渲重试)                            ← error 态不自动重试
[5] 解析失败提示 = true
[6] running 态 fetch 次数 = 1 | 是否媒体拉取 = false (期望 false)  ← 运行期零变化（唯一请求是 logs 发现桥）
[7] 优先用 media.transcript = true | url = /api/v1/media/file?path=%2Ftmp%2Fmedia-cache%2Ftranscript.json
[7] 卡片条数 = true                                          ← 方案 A 兼容位生效
[8] 404 原因 = true | 记录文件不存在 = true
[8] 找到重试按钮 = true
[8] 重试后拉到对话 = true | fetch 次数 = 2                      ← 手动重试可用
[9] 真实文件条数 = 100 | 卡片显示 = 100 条消息                 ← 真实 exec-2151 transcript（97KB）
[9] 弹窗渲染真实工具行 = 51 条 | 含工具摘要 ▸ = true
[9] 无异常渲染 = true
```

### 5.4 grep / git 自检

```console
$ grep -c "media/file" ui/node-widget.js ui/src/widget.js      → 4 / 4
$ grep -c "replayCache" ui/node-widget.js ui/src/widget.js     → 6 / 6
$ grep -c "加载历史对话" ui/node-widget.js ui/src/widget.js      → 2 / 2

$ git status --porcelain
 M nodes/pi-vibe-coding/flowx.json
 M nodes/pi-vibe-coding/ui/node-widget.js
 M nodes/pi-vibe-coding/ui/src/widget.js
?? docs/plans/pi-node-replay-probe.md      （上一轮探查报告）
?? docs/plans/pi-node-replay-impl.md       （本报告）
```

（main.py 无改动，`git diff --stat nodes/pi-vibe-coding/main.py` 为空。）

---

## 6. 风险与已知边界

| # | 风险 | 影响 | 缓解 / 说明 |
|---|---|---|---|
| 1 | **白名单依赖**：`media/file` 只能读白名单内路径 | workdir 在 `~/.flowx-probe` 之类白名单外时无法直读 | 明确报 403 原因 + 路径提示 + 重试；根治走 `props.media.transcript`（方案 A 物化，本次已留读取位）；或把 workdir 放进白名单 |
| 2 | **1.6MB 拉取** | 首次打开卡片多一次 1.6MB 请求 | 模块级缓存，同一执行只拉一次；`/media/file` 属宽松限流档（1200 次/分）；JSON 解析后内存占用与运行期同量级 |
| 3 | **缓存失效时机** | 同一 execution 重跑（`continue`/重跑）后文件内容变了，但前端仍用旧缓存 | 缓存 key 含 `execution.id`，重跑若复用同一 execution id → 需刷新页面（或点「重试」）才更新。回放态下正常操作（关/开弹窗、切节点）不会拿到脏数据 |
| 4 | **失败态不自动重试** | 瞬时网络抖动会让该节点一直显示失败原因 | 「重试」按钮 + 刷新页面；避免每次重渲都打一次 403 的请求风暴（权衡选择） |
| 5 | **transcript 只是末 100 条** | 超长任务回放只能看到最后 100 条（`OUT_MSGS=100`） | 与运行期一致（运行期也只看桥的这段窗口）；完整记录仍可通过路径在终端查看 |
| 6 | 渲染开销 | 100 条 × 长文本走 marked + DOMPurify | 与运行期完全相同的路径与量级（运行期同样渲染这批消息） |
| 7 | 桥存在但无消息（极少数） | `isReplayMode()` 允许多源叠加：桥在但无 `liveMessages` 时仍会拉 transcript | 这是有意的兜底（否则该场景永远空白）；不会与运行期实时流并存（实时流优先） |

---

## 7. 运维 / 验收提醒

- `flowx.json` 版本升到 1.5.0，**需在 Studio 重新 import 节点包**（`--overwrite`）才会刷新 UI bundle 与描述；
  本批次按纪律**不执行** `flowx-studio node import`（由后续批次统一部署）。
- 浏览器需强刷（Ctrl+Shift+R）以加载新 bundle（`node-widget.js` 变长，`updatedAt` 变更会破坏缓存）。
- 回放验证方式：选一条已结束的 pi 节点执行 → 卡片迷你预览应出现真实气泡与「N 条消息」，点开为完整对话 + 工具行。

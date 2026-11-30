# pi-vibe-coding 回放态对话可见性 —— 只读探查报告（exec-2151 / Probe2）

> 目标：让「实时对话」在**运行结束后（回放态）**也能看到，且**不得**把 transcript 塞回执行日志
> （1.4.0 之所以把 transcript 移出 outputs：100 条 × 5000 字 ≈ 43 万字符的单行日志会把日志工具打崩）。
>
> 本报告只读探查，**不修改任何业务代码**；所有结论都带 文件:行号 与 curl 实测输出。
> 探查时间：exec 2151（Studio `127.0.0.1:8080`，本次 pi 节点 = `Probe2`，workdir = 本 worktree）。

---

## 0. TL;DR（结论先行）

| # | 事实 | 证据 |
|---|---|---|
| 1 | Studio **没有** `/assets`、`/kv`、`/files`、`/executions/{id}/artifacts` 任何接口 | `main.go:265-292` 路由全表 + 实测 4 个路径全 404 |
| 2 | Studio 唯一的「任意文件」出口是 **`GET /api/v1/media/file?path=<abs>`**（白名单目录内，任意扩展名） | `handler/media_handler.go:59-120`，实测读 `.jsonl` 200/534186B，白名单外 403 |
| 3 | Studio 提供**节点→Studio 的单向媒体通道**：stdout 打一行 `FLOWX_MEDIA {...}`（http 源）→ Studio 服务端**拉取物化**到 `~/.flowx-studio/media-cache/executions/<id>/<node>/`（白名单内）→ 画布回放时以 `props.media[kind] = /api/v1/media/file?path=...` 下发 | `media_marker.go:20/96/154`、`media_cache.go:145`、`WorkflowCanvas.tsx:827-864`、`GlowNode.tsx:263-284` |
| 4 | 该 marker 行会被 Studio **从日志管道剥离**（不落库），所以对执行日志**零增长** | `media_marker.go:169-200` + `workflow.go:1400-1414`；DB 实测 11680 条日志中 marker 行 = 0 |
| 5 | local 执行器节点拿到的 env 只有 `FLOWX_WORKFLOW_ID / FLOWX_NODE_ID / FLOWX_EXECUTION_ID / FLOWX_PARAM_*`——**没有 Studio URL、没有 Studio token** | 本进程 env 实测 + `flowx/dag/workflow_execution.go:582-584` + `flowx-studio/internal/runtime/inject.go:36-37` + `service/node.go:464` |
| 6 | widget 的回放态 fetch 是**同源 cookie 认证**（不是显式 header token），可直接 GET `/api/v1/media/file` | `widget.js:575-604`（discover 无 Authorization 头）+ `server/auth.go:67-95` + `SetAuthCookie` |

**推荐方案 = A（marker + media-cache 物化）+ C（白名单直读兜底）**：
节点收尾时把 transcript 通过自身的只读桥暴露成 HTTP，打一行 `FLOWX_MEDIA`（kind=`transcript`），Studio 物化成媒体产物；
widget 回放态优先 `props.media.transcript`，退化到 `outputs.transcript_file` + `/media/roots` 前缀校验；
**零 Studio 二进制改动、日志零增长、回放拿到的是完整 transcript**。

---

## 1. Studio 是否有「按执行/节点读取任意文件或产物」的 HTTP API

### 1.1 路由全表（源码实证）

`flowx-studio/cmd/flowx-studio/main.go:265-292` 挂载 `/api/v1` 分组，各 handler 的 `RegisterRoutes`：

| 分组 | 路由 | 文件:行 |
|---|---|---|
| config | `GET/PUT /config/system` | `internal/handler/config_handler.go:31-32` |
| events | `GET /events`（SSE） | `event_handler.go:23` |
| nodes | `GET /nodes`、`GET /nodes/:id`、`GET /nodes/:id/ui/*filepath` … | `node_handler.go:33-41` |
| workflows | `GET/POST /workflows`、`/workflows/:id/run` … | `workflow_handler.go:32-40` |
| execut | `GET /executions`、`/:id`、`/:id/stream`、`/:id/logs`、`/:id/logs/export`、`/:id/nodes`、`/:id/yaml`、`/:id/media`、`Any /:id/nodes/:nodeId/service-proxy` | `workflow_handler.go:45-66` |
| audit / backup / executor / health | `/audit-logs`、`/backups*`、`/executors*`、`/api/v1/health` | 各自 handler |
| **media** | **`GET /media/file`、`GET /media/roots`、`POST /media/upload`** | `media_handler.go:59-61` |

`/api/v1` 分组统一套 `AuthMiddleware`（Bearer 或 `flowx_token` cookie）+ 分档限流（`main.go:267-272`）。

### 1.2 逐路径实测（token = `~/.flowx-studio/auth.token`，64 字符）

```bash
TOK=$(tr -d '\n' < ~/.flowx-studio/auth.token)
for p in assets kv files execution/1/artifacts; do
  printf "%-26s " "$p"; curl -s -m3 -o /dev/null -w "%{http_code}\n" \
    -H "Authorization: Bearer $TOK" "http://127.0.0.1:8080/api/v1/$p"
done
```
真实输出：
```
assets                     404
kv                         404
files                      404
execution/1/artifacts      404
```
（`~/.flowx-studio/assets/` 存在，但只是**节点包文件**的外置存储 `internal/assets/store.go:1-12`，无任何 HTTP 出口；
`~/.flowx-studio/asset_signing.key` 在**当前源码与 git 历史中均无引用**（`git grep asset_signing $(git rev-list --all)` 空），属历史遗留文件。）

### 1.3 media 出口（唯一可用通道）

```bash
# 白名单
curl -s -H "Authorization: Bearer $TOK" http://127.0.0.1:8080/api/v1/media/roots
# {"code":200,"data":{"roots":["/data/.../home/flowx-e2e-out","/data/.../home/flowx-output",
#   "/data/.../home/flowx-input","/data/.../home/workspace/github.com/LerkoX",
#   "/data/.../home/.flowx-studio/media-cache"]},"message":"success"}

# 白名单内读任意扩展名（本次运行自己的 pi 会话 jsonl）
P="$HOME/workspace/github.com/LerkoX/flowx-vibe-coding/.flowx/worktrees/flowx__exec-2151__WT3/"\
".pi-vibe/sessions/Probe2/2026-11-30T23-19-02-135Z_01a22ec1-....jsonl"
curl -s -o /dev/null -D - "http://127.0.0.1:8080/api/v1/media/file?path=$(urlencode "$P")" -H "Authorization: Bearer $TOK"
# HTTP/1.1 200 OK / Content-Length: 534186 / Content-Type: text/plain; charset=utf-8 / ETag + Range 支持

# 白名单外（~/.flowx-probe/...）
# {"code":403,"message":"path is outside of allowed media roots"}  http=403
```

要点（`media_handler.go:78-120`）：
- `path` 可 `~` 开头；做过 `Abs + EvalSymlinks` 再校验白名单，防穿越/软链逃逸；
- **不限扩展名**（图片/视频/JSON/文本都能出），`http.ServeContent` 自带 Range/ETag；
- 缺省白名单 = `~/flowx-output`、`~/flowx-input`（`config.go:104-108`），本机 config.yaml 额外加了
  `~/flowx-e2e-out`、`~/workspace/github.com/LerkoX`；运行期还会把 `<data.dir>/media-cache` 追加进去
  （`cmd/flowx-studio/main.go:146-150`）。

### 1.4 执行级「产物清单」接口（只给清单，不给任意文件）

```bash
curl -s -H "Authorization: Bearer $TOK" "http://127.0.0.1:8080/api/v1/executions/2139/media"
# {"code":200,"data":{"media":[
#   {"nodeId":"PersonTune","kind":"frame","name":"frame.png",
#    "path":"/data/.../.flowx-studio/media-cache/executions/2139/PersonTune/frame.png",
#    "size":4259931,"updatedAt":"2026-11-29T06:39:15Z"}, ...]}}
```
目录实况：`~/.flowx-studio/media-cache/executions/<execID>/<nodeID>/{<kind>.<ext>, source.json}`。
`kind` 由**文件名首个 `.` 之前**推断（`media_cache.go:251-266`），因此 `transcript.json` → `kind=transcript`。

### 1.5 `/executions/:id/nodes/:nodeId/service-proxy` 不能当文件通道

```bash
curl -s -H "Authorization: Bearer $TOK" \
 "http://127.0.0.1:8080/api/v1/executions/2151/nodes/Impl/service-proxy?path=/state&method=GET"
# {"code":409,"message":"no service connection recorded for node"}   ← pi 节点无 service_url 参数、preview 注册表已过期
curl -s ... "/executions/2139/nodes/PersonTune/service-proxy?path=/health"
# 200（pixelforge 节点有 params.service_url/service_token 兜底，见 service/workflow.go:1345-1360）
```
即：该代理是**第三方在线服务转发**（base/token 来自 preview 注册表，TTL 2h `workflow.go:1213-1214`），
不是「读本地文件」，回放态不可用。

---

## 2. 节点侧（local 执行器）能拿到什么凭据 / 地址

### 2.1 实测 env（本进程 = exec 2151 / Probe2 的子进程，继承节点 env）

```
FLOWX_NODE_ID=Probe2
FLOWX_EXECUTION_ID=2151
FLOWX_WORKFLOW_ID=exec-2151
FLOWX_PARAM_TASK=...
FLOWX_PARAM_WORKDIR=/data/.../flowx__exec-2151__WT3
FLOWX_PARAM_MODEL=deepseek/deepseek-flash
FLOWX_PARAM_TOOLS=read,grep,find,ls,write,bash
FLOWX_PARAM_TIMEOUT=3600
FLOWX_PARAM_BRIDGE_PORT=
FLOWX_PARAM_EXCLUDE_TOOLS=
```
**没有** `FLOWX_STUDIO_SERVER_URL`、**没有** Studio token、**没有** media-cache 路径。

### 2.2 注入逻辑（源码）

| 注入点 | 内容 | 文件:行 |
|---|---|---|
| flowx dag 运行时身份 | `FLOWX_WORKFLOW_ID`（= `exec-<id>`）、`FLOWX_NODE_ID` | `flowx/dag/workflow_execution.go:582-584` |
| flowx-studio 展开期上下文 | `FLOWX_EXECUTION_ID`、`FLOWX_NODE_ID` | `flowx-studio/internal/runtime/inject.go:36-37`（注释明确「实时预览不走 env 注入回调」） |
| 节点参数 | `FLOWX_PARAM_<NAME>` | `flowx-studio/internal/service/node.go:464` |

**结论**：节点**无法**自己调用 Studio API 上传内容（无 token/URL）。它唯一能「向外说」的通道就是
stdout（执行日志管道）——这正是 Studio 设计 marker 通道的原因（`inject.go:14-18` 注释）。

---

## 3. 现有节点怎么把产物交给画布（可直接复用）

### 3.1 通道全链（路线 A「媒体通道统一化」）

```
节点 stdout:  FLOWX_MEDIA {"kind":"...","mode":"replace|append","name":"x.json",
                          "source":{"type":"http","url":"http://127.0.0.1:PORT/x","token":"..."}}
    │  (执行器逐行 stdout → logger.Entry{Message, Output})
    ▼
flowx-studio service/workflow.go:1389 handleLogEntry
    ├─ 1389-1414: splitMediaMarkers() 把 marker 行从 Message/Output 中剥离（rest=="" 时整条不落库）
    └─ handleMediaMarker()  media_marker.go:96
         ├─ 更新 previewSrcs 注册表（service-proxy / interrupt 用）
         ├─ source.type=http → go Materialize()  media_cache.go:145   （服务端拉取，120s 超时，单文件上限 16MB）
         │                    落盘 <data.dir>/media-cache/executions/<id>/<node>/<name> + source.json
         ├─ source.type=local → RegisterLocal()  media_cache.go:201 （只写 manifest，path 必须已在媒体白名单内）
         └─ publishNodeMedia() → SSE 事件 node_preview{path}
    ▼
前端 WorkflowCanvas.tsx:827-864（回放/刷新时 GET /executions/:id/media → setNodeRuntimeData(nodeId,{media}))
    WorkflowCanvas.tsx:1047-1076（运行中 SSE node_preview → media[kind]=/api/v1/media/file?path=...&t=...）
    ▼
GlowNode.tsx:263-284 → props.media: Record<kind, url>   →  节点 widget
```

类型定义 `web/src/types/nodeWidget.ts:96-110`：
> `media?: Record<string, string>` —— kind → Studio 媒体出口 URL；**对比控件用 `media.input` 作原图**；
> 物化产物随媒体缓存（72h）持久可读。

### 3.2 marker 写法参考（现成实现）

`flowx-pixelforge-nodes/_common/flowx_client.py:984-1006`：
```python
def emit_media(kind, url=None, path=None, mode=None, name=None, mime=None, ...):
    m = {"kind": kind, "mode": mode, "name": name, "mime": mime}
    src = {"type": "http", "url": url, "token": tok} if url else {"type": "local", "path": path}
    m["source"] = src
    print("FLOWX_MEDIA " + json.dumps(m, separators=(",", ":")), flush=True)
```

### 3.3 能否用它上传一个 JSON 文本？—— **能，已实证**

| 检查项 | 结论 | 证据 |
|---|---|---|
| marker 行会被日志剥离（零增长） | ✅ | `media_marker.go:169-200`、`workflow.go:1400-1414`；DB 实测：11680 条日志中 marker 行 0 条（唯一命中是 agent 复述字符串） |
| 非图片扩展名能被服务 | ✅ | `media/file?path=...jsonl` → 200，534KB，`Content-Type: text/plain` |
| 单文件上限 16MB | ✅ 够（transcript 上限 800K 字符 ≈ 1.6MB，`main.py:71`） | `media_cache.go:70` |
| 非 `frame` kind 会进 `props.media`（不会被当预览图渲染） | ✅ | `WorkflowCanvas.tsx:845-864` 只有 `kind==='frame'` 进 `preview`，其余进 `media`；现网 `kind=input` 已这样用 |
| 服务端拉取与画布是否打开无关 | ✅ | `Materialize` 在 Studio 进程内异步执行，不依赖前端 |
| token 传递方式 | Studio 用 `Authorization: Bearer <token>` 拉（`media_cache.go:354-361`），而 pi 桥现用 `X-Vibe-Token` | **需在新端点同时接受 Bearer**（见方案 A 细节） |

---

## 4. widget 侧回放态可用接口 / 鉴权

`nodes/pi-vibe-coding/ui/src/widget.js`：

| 行 | 内容 |
|---|---|
| 47 | `BRIDGE_RE = /VIBE_BRIDGE\s+url=(\S+)\s+token=(\S+)/` 从执行日志里发现桥 |
| 575-604 | `discover()`：`fetch('/api/v1/executions/${id}/logs?node_id=...&limit=200')` —— **同源、无 Authorization 头**（靠 cookie） |
| 607-640 | `pollState()`：`fetch(bridge.url + '/state?since=')`，带 `X-Vibe-Token`（本机跨端口，故用自定义头 + `Access-Control-Allow-Origin: *`） |
| 465-469 | `messages()`：`return bridge && liveMessages.length ? liveMessages : []` ← **回放态直接空**（1.4.0 的降级点） |
| 434-463 | `transcriptRecordPath()` / `transcriptNotice()`：回放态提示「仅运行期可见 + 落盘路径」 |
| 518-529 | `info()`：`total: live ? live.total : null`（回放态不知道条数） |
| 1104-1125 | `renderModalMessages()`：无消息时渲染 `transcriptNotice()` |
| 770-800 | `renderMini()`：卡片迷你预览同样降级为「💬 实时对话仅运行期可见」 |

鉴权实测（同源 cookie 可行）：
```bash
curl -s -o /dev/null -w "%{http_code}\n" -b "flowx_token=$TOK" http://127.0.0.1:8080/api/v1/executions/2151   # 200
```
`internal/server/auth.go:67-95` 同时接受 `Authorization: Bearer` 与 `flowx_token` cookie；
cookie 由 SPA 入口页面种下（`server.go:104` `SetAuthCookie`，SameSite=Strict，30 天）。
`/api/v1/media/file` 属「重负载只读」宽松档（`auth.go:108-135` `IsHeavyReadPath`，1200 次/分），大文件/多次刷新不会 429。

**结论**：回放态 widget 直接 `fetch(props.media.transcript)`（同源、自动带 cookie、无需任何 header）**完全可行**。

---

## 5. 方案对比

### 方案 A（推荐）：transcript 走媒体通道物化，outputs 只留引用

**做法**
1. `main.py`：桥新增 `GET /transcript`（返回与落盘同源的 JSON 数组；鉴权接受 `X-Vibe-Token` **或** `Authorization: Bearer`）；
   `emit_outputs()` 末尾（`main.py:672` 之后、`main():804` 之前）打一行：
   ```python
   print("FLOWX_MEDIA " + json.dumps({
       "kind": "transcript", "mode": "replace", "name": "transcript.json", "mime": "application/json",
       "source": {"type": "http", "url": f"{bridge_url}/transcript", "token": token}}, separators=(",", ":")), flush=True)
   ```
   然后**等 Studio 拉走**（桥内记 `served` 标志，最长等 20s，实测 <0.2s）再 `server.shutdown()`（`main.py:805`）。
2. `ui/src/widget.js`：回放态（`!bridge && cur.status !== 'running'`）时
   `fetch(cur.media.transcript)` → `replayMessages`，融进 `messages()`；`info().total` 用其长度；
   失败/缺失时保持现有 `transcriptNotice()`。`python3 ui/build.py` 重建 bundle。
3. `flowx.json`：版本 1.5.0 + 描述更新（可选加 output `transcript_asset`）。
4. **不改 Studio**。

**日志影响**：零（marker 行被剥离，实测见 §3.3）。
**回放体验**：完整（与运行期同一份 messages，含工具条目 args/text 预算 1200/4000）。
**改动量**：main.py ≈ +35 行；widget.js ≈ +55 行；bundle 重建；无 Studio 改动。
**失败/离线兜底**：Studio 未拉取 → 无 media 条目 → widget 退回现有路径提示（`transcript_file`）；
media 缓存 TTL 72h / LRU 5GB 后过期 → 同样退回提示；节点崩溃未走到收尾 → 退回提示。
**回归风险**：低。实时桥 `/state` 轮询、模型行、错误分级、降级提示全部保留（只在"有 media 时"叠加新数据源）；
唯一新风险 = 收尾多等最多 20s（可用 `VIBE_TRANSCRIPT_ASSET=0` 关掉），以及 bridge 端点新增一个只读路径。
**对其他节点的副作用**：`kind=transcript` 是新的不透明标签，画布只把它塞进 `media` map，不影响任何现有渲染。

### 方案 B（退路）：outputs 回填**精简** transcript

**做法**：`emit_outputs()` 增加 `transcript_excerpt`（最后 N 条 × 每条 M 字符，text 主干 + 工具名），widget 复用
1.3.x 的 `JSON.parse(outputs.transcript)` 逻辑渲染（回放态只读，不轮询）。

**实测体积（同一份真实数据，本节点本次运行 pi 会话 157 条消息 / 193,031 字符正文）**

| 口径 | 字符数 | 相对 43 万 |
|---|---|---|
| 1.3.x 最坏（100 × 5000） | ~430,000 | 1× |
| 现网实测最大单行日志（DB `max(length(message))`） | 64,764 | 6.6× 更小 |
| **建议阈值 N=30 / M=600** | **10,479** | **41× 更小** |
| N=12 / M=400 | 4,178 | 103× 更小 |

**日志影响**：每个 pi 节点 +1 行 / ~10.5K 字符（`flowx-yaml` 每个字段都会被 echo 成独立日志行，
DB 实证 `transcript: "..."` 行在最坏情况达 64,764 字符）。可接受但不优雅；`LogViewer.tsx` 无截断（369 行，全文渲染）。
**回放体验**：仅片段（最近的对话），工具入参/输出被裁；无"完整"感。
**改动量**：main.py ≈ +12 行；widget.js ≈ +25 行；无 Studio 改动。
**兜底**：天然可靠（outputs 一定存在）。
**回归风险**：低（但把 1.4.0 刚摘掉的东西以缩小版加回来，日志噪音回潮；且 outputs 会进 metadata 快照/DB）。

### 方案 C（可作为 A 的兜底/零节点改动版）：widget 直读 `transcript_file` + 白名单校验

**做法**：widget 调 `GET /api/v1/media/roots` 判断 `outputs.transcript_file` 是否落在白名单根内，是则
`fetch('/api/v1/media/file?path=<urlencode(path)>')` 直接读；否则退回提示。

**实测**：本机 workdir（`~/workspace/github.com/LerkoX/...`，所有 `.flowx/worktrees` 都在其下）**在白名单内 → 可直读**；
`~/.flowx-probe/...` 类 workdir **403**（已实测）。
**日志影响**：零。**改动量**：widget.js ≈ +35 行；main.py 零改动；无 Studio 改动。
**兜底**：覆盖不到白名单外 workdir（需回退提示）。**回归风险**：极低（纯新增只读 fetch，多 1 次 `/media/roots` 请求，Strict 档 100/min 够用）。

### 对照表

| 维度 | A marker 物化 | B 精简 outputs | C 白名单直读 |
|---|---|---|---|
| 日志增长 | **0** | ~10.5K/节点 | **0** |
| 回放完整性 | **完整（同运行期）** | 片段 | 完整 |
| 改 Studio | 否 | 否 | 否 |
| 改节点 main.py | +35 行 | +12 行 | 0 |
| 改 widget | +55 行 | +25 行 | +35 行 |
| workdir 位置依赖 | 无 | 无 | **有**（须在白名单内） |
| 稳定性 | 依赖 Studio 拉取时序（本地毫秒级） | 最稳 | 稳 |
| 过期风险 | media 缓存 72h/LRU 5GB | 无（随 DB 保留） | 无 |

---

## 6. 推荐方案与落地清单

**推荐：A，并把 C 作为回放态的第二优先数据源；B 不采用**（理由：A/C 都是日志零增长且能拿到**完整**对话，
A 又不依赖 workdir 是否在白名单；B 需回填日志且只能给片段，正是 1.4.0 要消除的形态）。

回放态数据源优先级（widget `messages()`）：

```
1) bridge + liveMessages           （运行期，现状不变）
2) props.media.transcript  → fetch （方案 A：Studio 物化的副本，任意 workdir）
3) outputs.transcript_file → /media/roots 前缀校验 → /media/file（方案 C：白名单内直读，兜 A 物化失败）
4) transcriptNotice() 路径提示      （现有降级，兜 1~3 全失败）
```

### 6.1 改动清单（文件 : 位置 : 内容）

| 文件 | 位置 | 改动 |
|---|---|---|
| `nodes/pi-vibe-coding/main.py` | docstring 22-25 行 | 补一句「收尾以 FLOWX_MEDIA 上报 transcript 资源（回放态可见），日志零增长」 |
| 同上 | `BridgeHandler`（451-504） | 新增 `GET /transcript`：返回缓存 JSON（`_transcript_payload` 模块级变量，`emit_outputs` 里赋值）；鉴权 `_auth_ok()` 增加 `Authorization: Bearer <token>` 分支；打到该端点时置 `BridgeHandler.served = True` |
| 同上 | `emit_outputs()`（649-690） | 计算 `transcript` 后赋值 `BridgeHandler._transcript_payload = transcript`；末尾（写完文件、打印 flowx-yaml 前或后）`emit_transcript_media()` + `wait_media_pickup()` |
| 同上 | `main()` 804-805 | 无需改（等待逻辑放在 emit_outputs 内），或把 `wait_media_pickup()` 显式放在 `emit_outputs()` 与 `server.shutdown()` 之间 |
| 同上 | 新增函数 | `emit_transcript_media(port, token)`（打 marker 行）、`wait_media_pickup(timeout=20)`（轮询 `served`） |
| `nodes/pi-vibe-coding/ui/src/widget.js` | 465-469 `messages()` | 增加 `replayMessages` 数据源（fetch `cur.media.transcript` / 白名单直读），节流一次性加载 + 缓存（按 execution.id + kind 失效） |
| 同上 | 518-529 `info().total` | 有 replayMessages 时返回条数（修掉"回放态不显示条数"的既有小遗憾） |
| 同上 | 774-800 `renderMini()`、1104-1125 `renderModalMessages()` | 只在**四路都无数据**时才显示降级提示；有 replay 数据时正常渲染气泡 |
| `nodes/pi-vibe-coding/ui/node-widget.js` | — | `python3 ui/build.py` 重建（勿手改产物） |
| `nodes/pi-vibe-coding/flowx.json` | version/description | 1.4.0 → 1.5.0（Studio 需重新 import 才生效） |
| `nodes/pi-vibe-coding/mock.py` | — | 可选：mock 也打一行 marker（回放态在 mock 流水线里可预览），非必需 |
| Studio | — | **不改** |

### 6.2 关键时序细节（避免踩坑）

1. **必须等 Studio 拉走再退出**：`handleMediaMarker` 的 http 源是 `go func(){ Materialize(...) }()` 异步，
   节点 `server.shutdown()` 后进程退出 → 桥死 → 拉取 404。用「桥内 served 标志 + 轮询」而非固定 sleep，
   典型 <0.2s，最坏 20s 后放弃（记一行 warn 日志，不影响节点结果）。
2. **marker 行必须独占一行且 `flush=True`**（`splitMediaMarkers` 是按行扫描，`media_marker.go:169-200`）。
3. **`name` 必须带 `.json`**：`extFromMIME()` 对 `application/json` 兜底返回 `.jpg`（`media_cache.go:406-422`），
   只有 `name` 自带扩展名时才不会被改名；`kind` 由 `transcript.json` 的文件名前缀推出（`media_cache.go:251-266`）。
4. **token 用 Bearer**：Studio 拉取固定发 `Authorization: Bearer <token>`（`media_cache.go:354-361`），桥要同时接受
   `X-Vibe-Token`（widget 用）与 `Authorization`（Studio 用）。
5. **不要用 `source.type=local`**：`RegisterLocal` 只写 manifest 不复制文件（`media_cache.go:201-218`），
   且 `Index()` 不会把 manifest 列进媒体清单 → 画布拿不到；同时要求 path 已在白名单（workdir 不确定）。
6. **单文件 ≤16MB**：`OUT_CHARS=800_000` 上限下 transcript ≤ ~1.6MB，安全。
7. **`execution continue --from <node>` 重跑**会覆盖同名 `transcript.json`（`mode=replace`），画布刷新即得新版。

### 6.3 验收步骤（下次真机）

```bash
flowx-studio node import --type folder --path nodes/pi-vibe-coding --overwrite   # 1.5.0 生效
flowx-studio workflow run --id <pi 节点流水线> --wait
TOK=$(tr -d '\n' < ~/.flowx-studio/auth.token)
curl -s -H "Authorization: Bearer $TOK" http://127.0.0.1:8080/api/v1/executions/<id>/media | grep transcript
# → {"nodeId":"Impl","kind":"transcript","name":"transcript.json","path":".../media-cache/executions/<id>/Impl/transcript.json", ...}
curl -s -o /dev/null -w "%{http_code} %{size_download}\n" -b "flowx_token=$TOK" \
  "http://127.0.0.1:8080/api/v1/media/file?path=<上面 path>"
# → 200 <字节数>
# 再在画布回放态打开节点 → 对话弹窗应显示完整气泡；同时确认
python3 - <<'PY'  # 日志零增长核查
import sqlite3;c=sqlite3.connect("file:$HOME/.flowx-studio/studio.db?mode=ro",uri=True)
print(c.execute("select count(*) from execution_logs where message like '%FLOWX_MEDIA%'").fetchone())
PY
```

### 6.4 对 1.4.0 现有行为的回归风险清单

| 既有行为 | 风险 | 说明 |
|---|---|---|
| 实时桥 `/state` 轮询（1500ms） | 无 | 不改 |
| 🧠 模型行（get_state/消息兜底） | 无 | 不改 |
| 错误分级（终止性→失败，瞬时→成功+警告） | 无 | 不改 |
| 回放降级提示（路径提示） | 有（意图内） | 只在 A/C 拿到数据时替换为真实气泡；否则保留 |
| 执行日志体积 | 无 | marker 剥离，实测零增长 |
| 节点收尾耗时 | 轻微 | 最多 +20s（典型毫秒级）；可加 `VIBE_TRANSCRIPT_ASSET=0` 关闭 |
| media 缓存占用 | 轻微 | 每执行每节点 +≤1.6MB，`mode=replace` 不累积；TTL 72h / LRU 5GB 自动回收 |

---

## 7. 附录：本次探查用到的关键源码坐标

| 主题 | 坐标 |
|---|---|
| /api/v1 路由挂载 + 认证 + 限流 | `flowx-studio/cmd/flowx-studio/main.go:265-292` |
| media 出口（白名单/ETag/Range） | `internal/handler/media_handler.go:59-120`、`internal/server/auth.go:108-135` |
| Bearer/Cookie 鉴权与种 cookie | `internal/server/auth.go:67-95`、`internal/server/server.go:104` |
| 媒体 marker 解析/剥离/广播 | `internal/service/media_marker.go:18-200`、`internal/service/workflow.go:1389-1414` |
| 物化（http 拉取 / local 登记 / 清单） | `internal/service/media_cache.go:145-266`、`354-422` |
| 媒体缓存根进白名单 | `cmd/flowx-studio/main.go:146-150` |
| 回放态媒体清单 → props.media | `web/src/features/workflow-canvas/WorkflowCanvas.tsx:827-864`、`1047-1076` |
| props.media 类型契约 | `web/src/types/nodeWidget.ts:96-110`、`web/src/components/GlowNode.tsx:263-284` |
| 节点 env 注入（无 Studio 凭据） | `flowx/dag/workflow_execution.go:582-584`、`flowx-studio/internal/runtime/inject.go:36-37`、`service/node.go:464` |
| pi 节点桥与收尾 | `nodes/pi-vibe-coding/main.py:451-504`、`620-690`、`738-748`、`795-812` |
| pi widget 数据源/降级 | `nodes/pi-vibe-coding/ui/src/widget.js:47`、`434-529`、`575-640`、`770-800`、`1104-1125` |
| marker 写法参考（现网实现） | `flowx-pixelforge-nodes/_common/flowx_client.py:984-1006` |

# pi-vibe-coding 节点「显示当前实际使用模型」探查报告

> 探查日期：2026-11-30 · 探查节点：exec-2151 / ProbeModel · 仓库状态：clean（探查全程只读）
> 结论速览：**留空 model 参数时，真实默认模型 = `kimi-coding/k3-256k`（显示名 "Kimi K3-256K"），
> 运行时最可靠来源是节点已在发送的 RPC `get_state` 响应里的 `data.model` 对象——当前
> main.py 解析该响应时只取了 sessionId/sessionFile，把 model 字段扔掉了。**

---

## 1. main.py 侧：pi 命令行拼接与事件解析

### 1.1 命令行拼接（--model 留空时**不传**）

`nodes/pi-vibe-coding/main.py:155-160`（参数读取，VIBE_MODEL / FLOWX_PARAM_MODEL / MODEL 三级回退）：

```python
def param(name, default=""):
    for key in ("VIBE_" + name.upper(), "FLOWX_PARAM_" + name.upper(), name.upper()):
        v = os.environ.get(key)
        if v:
            return v
    return default
```

`main.py:518`：`model = param("model")` → 留空即空串。

`main.py:289-296`（PiRpc 启动命令拼接）：

```python
def __init__(self, workdir, sessions_dir, model, resumed, on_event, extra_args=None, extra_env=None):
    args = ["pi", "--mode", "rpc", "--session-dir", sessions_dir]
    if resumed:
        args.append("-c")
    if model:                      # ← 留空（空串）时不加 --model
        args += ["--model", model]
```

即：**留空时 pi 完全按自己的默认模型解析逻辑启动**（见 §2b 的解析优先级）。

### 1.2 输出事件解析：不是 `--output-format json`，是 `--mode rpc` 的 JSONL 行流

`main.py:331-347`（`PiRpc._read_loop`）逐行 `json.loads` pi stdout 的事件流。
协议形态（pi 官方文档 `docs/rpc.md`）：stdin 写 JSON 命令、stdout 读 `response` / 会话事件，
严格 JSONL（LF 分帧）。**不是** `--output-format json`（pi 没有这个 flag，一次性输出是
`--mode json`，节点用的是长驻 `--mode rpc`）。

### 1.3 事件/会话元数据里的真实模型标识（三个现成来源，全部被忽略）

**(a) `get_state` 响应的 `data.model`（权威来源）** — `main.py:421-427`：

```python
if cmd == "get_state" and ev.get("success"):
    with state.lock:
        state.session_id = data.get("sessionId", "")
        state.session_file = data.get("sessionFile", "")
    log(f"pi 会话: {state.session_id}")
```

只取了 sessionId / sessionFile。pi 文档（`rpc-commands.md` §get_state）明确：

> The `model` field is a full Model object, or omitted when no model is selected.

节点启动时**已经发送** `get_state`（`main.py:585`：`pi.send({"type": "get_state"})`），
所以数据已经流过手里，只是没接。本机实测（`pi --mode rpc --no-session` + get_state）：

```json
{"type":"response","command":"get_state","success":true,"data":{
  "model":{
    "id":"k3-256k","name":"Kimi K3-256K","api":"openai-completions",
    "provider":"kimi-coding","baseUrl":"https://api.kimi.com/coding/v1",
    "reasoning":true,"input":["text","image"],
    "contextWindow":262144,"maxTokens":262144, ...},
  "thinkingLevel":"high", "sessionId":"...", ...}}
```

**(b) assistant 消息的 provider/model 字段** — `main.py:466-481`（`message_end` 处理）：

```python
elif t == "message_end":
    msg = ev.get("message") or {}
    role = msg.get("role")
    ...
    elif role == "assistant":
        state.add("assistant", text_of_content(content), tools=tool_calls_of(content))
```

pi 的 AssistantMessage（`message-types.md`）自带 `api` / `provider` / `model` /
`responseModel` 字段（"Assistant messages name the model that produced them"）。
本机会话文件实测：assistant 消息含 `"provider":"zai-coding-cn","model":"glm-5.3"`（当前探查
运行显式传了 --model）。`message_end` 事件里的 `message` 就是同一结构——可作兜底/实时刷新。

**(c) 会话文件的 `model_change` 条目（持久化兜底）** — pi 会话 JSONL 第 2 行：

```json
{"type":"model_change","id":"...","provider":"kimi-coding","modelId":"k3-256k",...}
```

节点会话目录 `<workdir>/.pi-vibe/sessions/<节点ID>/`（`main.py:537-541`）下的文件已实测
验证（ProbeModel 旧会话记录 `kimi-coding/k3-256k`）。适合节点结束后回放态读取。

### 1.4 当前状态字段里的 "model" 是**参数原值**，不是实际模型

`main.py:173`：`self.model = model`（= 参数原值）；`main.py:261`：snapshot 输出
`"model": self.model` → **留空时桥上永远是空串**。`emit_outputs`（`main.py:493-509`）
不含任何模型字段。这是「UI 不显示模型」的直接现状。

---

## 2. 留空时「实际默认模型」的可靠来源（优先级 + 实测验证）

### a) ⭐ pi 事件流 get_state 响应的 `data.model`（最可靠，已实测）

- 字段路径：`response.data.model` → `provider` + `id`（拼 `provider/id`），展示名取 `name`。
- 节点 main.py 在 pi rpc 启动后 1 秒（`main.py:584-585`）已经发送 `get_state`，零新增请求。
- 它反映的是**该 pi 进程本次启动实际解析出的模型**（含 --model 透传、项目级/用户级设置
  的一切覆盖效果），天然正确，无需自己复刻解析优先级。
- 注意点：文档说「no model selected 时 omitted」→ 需兜底（见 b/c）。
- 可行性：✅ 已在本机实测拿到（见 §1.3 输出）。

### b) pi 配置文件（静态兜底，已实测）

解析优先级（pi 文档 `settings.md` / `configuration.md`）：
CLI `--model` > 项目 `.pi/settings.json`（需项目信任，**本仓库无此文件**）>
用户 `~/.pi/agent/settings.json`（`defaultProvider`/`defaultModel`）> Automatic。

本机查询命令（只读，可直接执行）：

```bash
grep -E '"default(Provider|Model)"' ~/.pi/agent/settings.json
# → "defaultProvider": "kimi-coding"
#   "defaultModel": "k3-256k"
```

另有 `pi --list-models`（列出全部可用模型目录，不含默认标记）、
`PI_CODING_AGENT_DIR` env 可改 agent 目录（本机未设，即 `~/.pi/agent`）。
缺点：静态值可能与本次运行的 CLI/env 覆盖不一致，只配当兜底与文案来源。
可行性：✅ 实测一致（settings 值 = get_state 返回值 = kimi-coding/k3-256k）。

### c) 节点 env / 传入参数（仅能判断「用户没填」，拿不到真实默认）

`printenv | grep VIBE_MODEL` → 空 = 留空。只能区分「显式指定 vs 留空」，无法得出
pi 实际默认——不满足需求本体，只配做分支判断。可行性：✅（用途受限）。

**结论：运行时拿真实模型名 = 解析 get_state 响应的 `data.model`（a），b 作静态兜底、
c 判空分支；assistant `message_end` 的 provider/model 可在 get_state 无 model 时兜底
并在每回合刷新。**

---

## 3. 状态桥 / 数据链路

链路：main.py 起本地只读 HTTP 桥 → 画布 widget 轮询 `GET /state`。

- 桥启动：`main.py:566-576`（ThreadingHTTPServer，127.0.0.1，`bridge_port=0` 内核自动分配），
  stdout 打印发现行 `VIBE_BRIDGE url=http://127.0.0.1:<port> token=<token>`（`main.py:575`）。
- `/state` 响应体 = `State.snapshot(since)`（`main.py:246-273`，完整 JSON，见 §1.4）。
- 路由与鉴权：`main.py:382-394`（GET /state、/health；`X-Vibe-Token` 401 保护）。
- widget 侧发现：`ui/src/widget.js:470-497`（`discover()` 拉
  `/api/v1/executions/{id}/logs?node_id=<本节点>` 解析 VIBE_BRIDGE 行）→
  `pollState()`（`widget.js:507-533`）每 1.5s 轮询 `/state`。

**最合适的塞字段位置**：`State.snapshot()`（main.py:261 现有 `"model": self.model` 处）。
推荐字段：

- `model_requested`：参数原值（留空 = ""，向后兼容语义更清晰；也可保留现名 `model` 不动）
- `model_actual`：pi 实际模型 `"provider/id"`（来自 get_state `data.model`；留空时自动等于
  pi 默认）+ 可选 `model_name`（显示名，如 "Kimi K3-256K"）

节点结束后的回放态桥会退出（widget 降级读 outputs，`widget.js:415-428`），因此
**`emit_outputs`（main.py:493-509 的 fields dict）也要加同名输出**（如 `model`），并在
**flowx.json outputs 数组声明**（当前 12 项，见 `nodes/pi-vibe-coding/flowx.json` outputs 节，
无 model 项）——Studio 的 outputs 契约按声明下发，不声明则 widget 回放态拿不到。
bridge payload 本身无需结构变更（snapshot 顶层加字段即可，widget 直接读 `live.model_actual`）。

---

## 4. widget.js 侧现状与插入位置

头部现状（`ui/src/widget.js:116-135`）：三盏红绿灯 + 右侧 `statusLabel`（状态文字，
`margin-left:auto` 右贴边）。参数区已有模型输入框（`widget.js:340`）：
`paramField('model', '模型', { hint: '留空用 pi 默认模型' })` —— 留空时就是一个空输入框，
没有任何「当前实际用什么」的提示，这正是用户痛点。

**候选位置①（推荐）：infoBox 运行时信息区**（`widget.js:346-372`，与 `branchLine`
🌿 分支行、`sessionLine` 🔑 会话行并列）——加一行 `modelLine`，如
`🧠 kimi-coding/k3-256k`，有数据才显示（同 branch/session 的条件渲染，
`render()` 在 `widget.js:563-568`）。理由：语义一致（运行时事实信息）、渲染路径现成
（`info()` 函数 `widget.js:432-444` 加一个字段即可）、不挤占紧凑的头部。

**候选位置②：头部 header**（`widget.js:116-135`），statusLabel 左侧加一个小徽章
`kimi-coding/k3-256k`（faint 色等宽字体）。优点是常驻可见；缺点是 header 已较挤
（三灯+状态文字），且编辑态（尚未运行、拿不到实际模型）只能显示参数原值。

样式建议：等宽字体（与 INPUT_CSS 一致 `ui-monospace,Menlo`）、
`color:var(--nw-text-dim)`、`title` 放完整显示名（如 "Kimi K3-256K · thinking: high"）；
弹窗头部 `headInfo`（`widget.js:725-729`）可顺带拼接模型（可选增强）。

---

## 5. 改造方案（未动手，仅方案）

| # | 文件:行 | 改动 |
|---|---|---|
| 1 | `nodes/pi-vibe-coding/main.py:167-176`（State.__init__） | 新增 `self.model_actual = model`（初始=参数值）、`self.model_name = ""` |
| 2 | `main.py:421-427`（handle_event get_state 分支） | 解析 `data.get("model")` → `state.model_actual = f"{m['provider']}/{m['id']}"`、`state.model_name = m.get("name","")`；model 缺省时置 `""` 留给 message_end 兜底 |
| 3 | `main.py:466-481`（message_end assistant 分支） | 兜底刷新：`msg.get("provider")/msg.get("model")` 非空时回填 model_actual（get_state 无 model 时也能拿到；也覆盖运行中切换模型的场景） |
| 4 | `main.py:246-273`（snapshot） | 输出 `"model_actual": self.model_actual`（保留现有 `"model"` 参数原值字段不动，向后兼容） |
| 5 | `main.py:493-509`（emit_outputs fields） | 加 `"model": state.model_actual`（+可选 model_name） |
| 6 | `nodes/pi-vibe-coding/flowx.json` outputs 数组 | 声明 `{"name":"model","type":"string","description":"本次运行实际使用的模型（provider/id；参数留空时为 pi 默认模型）"}`；params 里 model 的 description 可顺带改提示（如「留空使用 pi 默认模型（运行后 UI 显示实际值）」） |
| 7 | `ui/src/widget.js:346-372` + `432-444` + `render()` 563 附近 | infoBox 加 modelLine；`info()` 加 `model: (live && live.model_actual) \|\| o.model \|\| ''`；render 中 `modelLine.textContent = '🧠 ' + i.model`、有值才显示 |
| 8 | `ui/build.py`（无需改代码本身） | widget.js 改完必须执行 `python3 ui/build.py` 重新生成 `ui/node-widget.js`（build.py:44-56 输出流程），否则画布加载的还是旧 bundle |
| 9 | `mock.py:35-53`（fields） | 顺带加 `"model": "kimi-coding/k3-256k"` 假数据，保证 UI 预览路径可测（可选） |

**字段命名建议**：桥/输出统一 `model`（实际模型，`provider/id` 形如
`kimi-coding/k3-256k`）；参数原值如需保留语义改叫 `model_requested`（或维持现状不动，
桥上已有 `model` 字段名可被 `model_actual` 增量替代，避免破坏现有消费者——经查
widget 当前**并未消费** `live.model`，重命名风险为零）。

**展示文案**：
- 参数留空 + 已知实际模型：`🧠 pi 默认 · kimi-coding/k3-256k`（title: "Kimi K3-256K"）
- 参数显式指定：`🧠 zai-coding-cn/glm-5.3`（不加前缀，或 `🧠 指定 · ...`）
- 未知/未上报（get_state 无 model 且尚无 assistant 回复）：`🧠 模型待上报…`；
  节点已结束仍未知 → `🧠 pi 默认（未上报）`
- 回放态（桥已退）：读 `outputs.model`，无则显示「（历史执行未记录模型）」

**是否动 flowx.json / build.py**：flowx.json **需要**（outputs 声明，§3）；build.py 本身
不改但**必须重跑**构建；mock.py 建议同步。参数面板 `paramField('model')` 的 hint
（widget.js:340）可改为「留空用 pi 默认（下方显示实际模型）」。

---

## 6. 并行多实例的串台防护（现有机制已覆盖，新字段天然继承）

- **每节点独立桥端口**：`bridge_port` 默认 0，内核自动分配（`main.py:546, 566-568`，
  注释明确「避免并行节点端口冲突」，exec 149 事故教训——不用先探测再绑定的两步式选口）。
- **每节点独立 token**：`secrets.token_hex(8)`（`main.py:562`），`/state` 鉴权
  （`main.py:354-361`），跨桥误连会 401。
- **widget 侧按节点过滤发现**：`discover()`（widget.js:470-497）请求的是
  `/api/v1/executions/{execution.id}/logs?node_id=<cur.nodeId>`——日志按节点 ID 过滤，
  各节点组件只会解析到**自己节点打印的** VIBE_BRIDGE 行，拿自己的 url+token。
- 因此新增的 `model_actual` 走 `/state` 通道，并行 N 个节点各自轮询各自桥，
  **不存在串台**；唯一注意点：多个本节点共用同一 workdir 时，各自 pi 进程的模型
  解析互不影响（会话目录也按 FLOWX_NODE_ID 隔离，`main.py:537-541`），回放态读
  outputs.model 也是各执行快照各自的值。

---

## 附：本机验证记录（只读命令）

```bash
pi --version                     # 1.3.0
pi --help                        # 确认 --model/--mode rpc/--session-dir 语义
grep -E '"default(Provider|Model)"' ~/.pi/agent/settings.json
#   "defaultProvider": "kimi-coding" / "defaultModel": "k3-256k"
pi --mode rpc --no-session <<< '{"type":"get_state"}'   # data.model = kimi-coding/k3-256k
ls ~/.pi/agent/                 # settings.json / models-store.json / auth.json …
cat .pi-vibe/sessions/ProbeModel/*.jsonl | grep model_change  # 实测 model_change 条目
printenv | grep VIBE_           # 本节点 VIBE_MODEL=zai-coding-cn/glm-5.3（显式指定对照组）
```

对照组实证：本探查运行显式传了 `--model zai-coding-cn/glm-5.3`（会话文件 assistant
消息即 `zai-coding-cn/glm-5.3`）；同目录早一轮未传 model 的会话记录为
`kimi-coding/k3-256k`（= settings 默认）——「留空→get_state/会话记录反映真实默认」
的行为链完整闭环。

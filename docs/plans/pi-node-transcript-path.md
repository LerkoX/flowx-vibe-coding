# pi-vibe-coding transcript 落盘位置与命名修复 —— 实施报告（1.6.0）

> 任务：transcript 落盘改到 **workdir 之外的稳定目录**，文件名**含节点 ID**（同执行多节点不覆盖）。
> 实施：`nodes/pi-vibe-coding/main.py`（`transcript_dir()` / `transcript_file_name()` / `transcript_file_path()` / `write_transcript_file()` 重写）
> ＋ `nodes/pi-vibe-coding/flowx.json`（`version 1.5.0 → 1.6.0`、描述更新）。
> **不动**回放拉取逻辑（`ui/src/widget.js` 1.5.0 实现原样保留），**不动**其它输出字段。
> 本报告所有结果均为本机真实执行输出（2026-12-01，Termux + Studio `127.0.0.1:8080`）。

---

## 1. TL;DR

| 项 | 1.5.0（旧） | 1.6.0（新） |
|---|---|---|
| 落盘目录 | `<workdir>/.pi-vibe/transcripts/`（**worktree 内**） | `VIBE_TRANSCRIPT_DIR` → 默认 `~/flowx-output/vibe-transcripts/` → 兜底 workdir |
| 文件名 | `<执行ID>.json`（`exec-2151.json`） | `<执行ID>-<节点ID>.json`（`exec-2151-Impl5.json`） |
| 同执行多节点 | **互相覆盖**（只剩最后一份） | 各写各的文件 |
| worktree 回收（`git-merge remove_after=1`） | **记录随之消失** | 记录不受影响（在 workdir 外） |
| 回放能否读到 | 404（文件已被删） | 200（`~/flowx-output` 在 Studio 媒体白名单内） |
| 落盘日志 | `transcript 已落盘: <路径>（N 字符）` | `transcript 落盘: <路径>（N 条 / M 字符）` |

---

## 2. 问题复现（exec 2151，两个证据）

### 证据 1：记录落在 git worktree 里，收尾 `git-merge remove_after=1` 把 worktree 连同记录一起删掉

`flowx-studio execution get --id 2151 --json` 的 metadata 里，5 个 pi 节点的
`transcript_file` 全部指向 worktree 内路径：

```console
$ flowx-studio execution get --id 2151 --json | python3 -c "…提取 *.transcript_file…"
transcript_file 条目数 = 5
  Ckpt2.transcript_file   -> …/.flowx/worktrees/flowx__exec-2151__WT2/.pi-vibe/transcripts/exec-2151.json
  Fix.transcript_file     -> …/.flowx/worktrees/flowx__exec-2151__WT2/.pi-vibe/transcripts/exec-2151.json
  Impl5.transcript_file   -> …/.flowx/worktrees/flowx__exec-2151__WT3/.pi-vibe/transcripts/exec-2151.json
  Probe2.transcript_file  -> …/.flowx/worktrees/flowx__exec-2151__WT3/.pi-vibe/transcripts/exec-2151.json
  Verify3.transcript_file -> …/.flowx/worktrees/flowx__exec-2151__WT2/.pi-vibe/transcripts/exec-2151.json
```

worktree 已被 merge 收尾删除（只剩还没收尾的 WT4）：

```console
$ git worktree list
…/flowx-vibe-coding                            ccd5726 [main]
…/.flowx/worktrees/flowx__exec-2151__WT4       ccd5726 [flowx/exec-2151/WT4]
…/.flowx/worktrees/flowx__exec-2152__WT        687e833 [flowx/exec-2152/WT]
…
$ ls .flowx/worktrees/        # WT / WT2 / WT3 全没了
flowx__exec-2151__WT4/  flowx__exec-2152__WT/  flowx__exec-2153__WT/  flowx__exec-2154__WT/
$ ls .flowx/worktrees/flowx__exec-2151__WT4/.pi-vibe/transcripts
ls: cannot access '…': No such file or directory      ← 记录已不存在
```

回放态拉取这些路径直接 404（**不是**白名单问题——`.flowx/worktrees` 所在根在 `media roots` 里，
是文件本身没了）：

```console
$ curl -s -b "flowx_token=$TOK" \
    "http://127.0.0.1:8080/api/v1/media/file?path=<urlencode WT2/.pi-vibe/transcripts/exec-2151.json>"
http=404
{"code":404,"message":"file not found"}
```

⇒ **回放永久看不到**这批对话（1.5.0 的回放拉取逻辑本身没问题，是文件被工作流收尾删掉了）。

### 证据 2：文件名只用执行 ID ⇒ 同一执行的多节点互相覆盖

上面 5 个节点，同一 worktree 内的 3 个（WT2 的 Ckpt2/Fix/Verify3）与 2 个（WT3 的 Impl5/Probe2）
**共用同一个 `exec-2151.json`**：后写者覆盖先写者，最终每个 worktree 只剩 1 份，且无法判断是谁的。

（同机旧执行也一致：`exec-2152/2153/2154` 各只有 1 个 pi 节点，`transcripts/` 里各只有 1 个 `exec-<ID>.json`
——单节点掩盖了这个缺陷。）

---

## 3. 新的路径优先级

| 优先级 | 来源 | 结果 |
|---|---|---|
| 1 | env `VIBE_TRANSCRIPT_DIR`（绝对路径；相对路径按节点 CWD 解析） | **显式指定则只用它**；不可写 → 直接走第 3 级兜底（不静默改投默认目录，以免掩盖配置错误） |
| 2 | 默认 `~/flowx-output/vibe-transcripts/` | Studio 媒体白名单默认包含 `~/flowx-output` ⇒ 回放可直接读 |
| 3 | 兜底 `<workdir>/.pi-vibe/transcripts/` | 仅在 1/2 不可写时使用，并打一条 warn（回放可能失效） |

「可写」判定不是 `os.access` 而是**写探针文件**（`_writable_dir()`：`makedirs` + 写 `.vibe_probe_<pid>` + 删），
避免 root/只读挂载/配额等 `os.access` 误判的场景。

不论目录怎么选，**写盘失败都只返回空串 + warn，绝不让节点失败**（`transcript_file` 输出为空串，
画布回放退化成「路径提示」文案，与 1.5.0 行为一致）。

目录解析发生在 `write_transcript_file()` 内部，**不新增任何输出字段/环境变量依赖**。

---

## 4. 命名规则

```
<执行ID>-<节点ID>.json          # 例如 exec-2151-Impl5.json
```

- **执行 ID** = `FLOWX_WORKFLOW_ID`（Studio 中为 `exec-<ID>`）；缺失（手动运行）回退 pi 会话 ID，再回退 `run-<时间戳>`。
- **节点 ID** = `FLOWX_NODE_ID`（引擎自动注入，与 1.2.0 起「会话按节点隔离」同源）。
- 不安全字符（`[^A-Za-z0-9_.-]`）替换为 `_`，整体截断 120 字符：`Impl 5/x:y` → `Impl_5_x_y`。
- **节点 ID 缺失** → 退回 `<执行ID>.json` 并 warn
  （`⚠️ 无 FLOWX_NODE_ID，transcript 文件名退回 <执行ID>.json（同执行多节点会互相覆盖）`）。
- 重跑同一执行同一节点仍会覆盖自己的旧文件（路径可预测，画布提示可直接引用）——这是有意保留的语义。

落盘日志：

```
[pi-vibe-coding] transcript 落盘: /…/flowx-output/vibe-transcripts/exec-2151-Impl5.json（100 条 / 419677 字符）
[pi-vibe-coding] ⚠️ transcript 目录不可用（VIBE_TRANSCRIPT_DIR: /proc/nope）: [Errno 2] No such file or directory: '/proc/nope'
[pi-vibe-coding] ⚠️ transcript 回退到 workdir 内目录（worktree 回收会一并删除，回放可能失效）: <workdir>/.pi-vibe/transcripts
[pi-vibe-coding] ⚠️ transcript 落盘失败（不影响节点结果）: <异常>
```

---

## 5. 对回放的影响（为什么必须在 media 白名单内）

1.5.0 的回放通道是**同源直读**：

```js
fetch('/api/v1/media/file?path=' + encodeURIComponent(outputs.transcript_file),
      { credentials: 'same-origin' })
```

服务端只允许 `media roots` 内的路径（本机实测根）：

```console
$ curl -s -b "flowx_token=$TOK" ".../media/file?path=<~/flowx-output/vibe-transcripts/exec-probe-P0.json>"
http=200  bytes=39
[{"i":0,"role":"user","text":"probe"}]

$ curl -s -b "flowx_token=$TOK" ".../media/file?path=%2Fproc%2Fnope%2Fx.json"
http=404  {"code":404,"message":"file not found"}
```

所以：

- 默认目录必然选在 `~/flowx-output` 之下（白名单内，且**不受 worktree 生命周期影响**）；
- 若用 `VIBE_TRANSCRIPT_DIR` 指到白名单外，回放会退化成 1.5.0 已有的降级文案
  （`HTTP 403/404 · 该目录不在 Studio 媒体白名单内` + 路径提示 + 重试），**运行期与日志不受影响**；
- widget 侧**零改动**：仍然只认 `outputs.transcript_file` 的绝对路径，本批只改「这个路径指向哪里」。

---

## 6. 改动清单

### 6.1 `nodes/pi-vibe-coding/main.py`

| 位置 | 改动 |
|---|---|
| 文件头 docstring（对话记录一段） | 落盘位置改为「`VIBE_TRANSCRIPT_DIR` / 默认 `~/flowx-output/vibe-transcripts/` / 兜底 workdir」，并说明文件名 `<执行ID>-<节点ID>.json` |
| 环境变量 docstring | 新增 `VIBE_TRANSCRIPT_DIR`；`FLOWX_NODE_ID` 说明补「transcript 文件名后缀」 |
| 常量 | 新增 `DEFAULT_TRANSCRIPT_DIR = "~/flowx-output/vibe-transcripts"`（含「为什么不能在 workdir 内」的注释） |
| `safe_name()`（新） | 文件名安全化（原内联逻辑抽出，供执行 ID 与节点 ID 复用） |
| `_writable_dir()`（新） | `makedirs` + 写探针文件验证可写 |
| `transcript_dir()`（新） | 三级优先级 + 每级失败打 warn + 兜底 workdir 再 warn |
| `transcript_file_name()`（新） | `<执行ID>-<节点ID>.json`；nodeId 缺失退回并 warn |
| `transcript_file_path()` | 改为 `transcript_dir(state) / transcript_file_name(state)`（**旧「`<workdir>/.pi-vibe/transcripts/<name>.json`」逻辑已删除**） |
| `write_transcript_file()` | 签名加可选 `count=None`（用于日志条数；缺省时自行 `json.loads` 计数）；日志格式改为 `transcript 落盘: <路径>（N 条 / M 字符）`；失败分支不变（返回 `""` + warn） |
| `emit_outputs()` | 调用处传 `count=len(msgs)`；注释同步 |

**未改动**：`outputs` 字段集合（仍 14 个、无 transcript 巨字段）、`status/summary/conclusion/tool_stats/...` 语义、
会话隔离逻辑、桥接、错误分级、超时处理。

### 6.2 `nodes/pi-vibe-coding/flowx.json`

- `version: 1.5.0 → 1.6.0`
- `outputs[transcript_file].description` →
  「完整对话记录文件绝对路径（默认 `~/flowx-output/vibe-transcripts/<exec>-<node>.json`，可用 `VIBE_TRANSCRIPT_DIR` 覆盖；不受 worktree 回收影响）」
- 顶层 `description` 里「对话记录落盘到 `<workdir>/.pi-vibe/transcripts/<执行ID或会话ID>.json`（不占执行日志）」
  → 「对话记录落盘到 **workdir 之外的稳定目录**（1.6.0：默认 `~/flowx-output/vibe-transcripts/<执行ID>-<节点ID>.json`，
  可用 `VIBE_TRANSCRIPT_DIR` 覆盖，不可写时兜底 `<workdir>/.pi-vibe/transcripts/`；不占执行日志）」
- 仅此 3 行改动（`git diff --stat`：`flowx.json | 6 +++---`），未重整格式化。

### 6.3 未改动（本批边界）

- `ui/src/widget.js`、`ui/node-widget.js`（回放拉取 1.5.0 实现原样；bundle md5 未变，见 §7.3）
- `mock.py`
- 其它节点包、`docs/` 之外的任何代码

---

## 7. 自检（真实输出）

### 7.1 py_compile

```console
$ python3 -m py_compile nodes/pi-vibe-coding/main.py && echo "py_compile OK"
py_compile OK
```

### 7.2 离线单测（`/data/data/com.termux/files/home/.flowx-probe/transtest/test_transcript_path.py`）

做法：只 `import` main.py 的纯函数（不启 pi、不联网），用假 `State`（`workdir=临时目录`、`session_id` 假值）
＋临时 `HOME` 隔离默认目录，覆盖四个要求的场景 + 补充场景。

```console
main.py = …/nodes/pi-vibe-coding/main.py
HOME = /data/data/com.termux/files/usr/tmp/fakehome-4lbu_21a
workdir = /data/data/com.termux/files/usr/tmp/transtest-fyuo49nn/worktree

[场景 1] 无 VIBE_TRANSCRIPT_DIR → 默认目录 + 执行ID-节点ID
  ✅ 路径 = ~/flowx-output/vibe-transcripts/exec-2151-Impl5.json  | …/fakehome-4lbu_21a/flowx-output/vibe-transcripts/exec-2151-Impl5.json
  ✅ 在 workdir 之外
  ✅ 目录已创建
  ✅ write 返回实际路径
  ✅ 文件已落盘
  ✅ 落盘日志含 条数/字符  | [pi-vibe-coding] transcript 落盘: …（1 条 / 35 字符）

[场景 2] VIBE_TRANSCRIPT_DIR 生效
  ✅ 路径以 env 目录开头  | …/transtest-fyuo49nn/x/exec-2151-Impl5.json
  ✅ 文件名仍含节点 ID
  ✅ env 目录文件已落盘
  ✅ 默认目录未被本场景写入（env 优先）

[场景 3] 同执行多节点互不覆盖
  ✅ 两个节点两个文件  | exec-2151-Impl1.json vs exec-2151-Impl5.json
  ✅ 两文件都在（A 未被覆盖）
  ✅ A 内容仍是 A
  ✅ 文件名格式 <exec>-<node>.json
  ✅ 不安全字符被替换  | exec-2151-Impl_5_x_y.json
  ✅ nodeId 缺失退回 <exec>.json  | exec-2151.json
  ✅ nodeId 缺失打 warn

[场景 4] 目录不可写 → 兜底 <workdir>/.pi-vibe/transcripts/
  ✅ 未抛异常
  ✅ 兜底到 workdir 内  | …/worktree/.pi-vibe/transcripts/exec-2151-Impl5.json
  ✅ 兜底文件已落盘
  ✅ 兜底打 warn
  ✅ 默认目录不可写时兜底 workdir   （HOME=/proc 模拟默认目录不可用）
  ✅ 两次 warn（env/默认 与 兜底）

[补充] 极端不可写（workdir 本身不可写 chmod 500）→ 返回空串，节点不失败
  ✅ 返回空串  | ''
  ✅ 打 warn 不抛异常  | ⚠️ transcript 落盘失败（不影响节点结果）: [Errno 13] Permission denied: …

=== 结果: 25 通过 / 0 失败 ===   (exit=0)
```

补充校验 `emit_check.py`（端到端跑 `emit_outputs`，假 State 6 条消息）：

```console
transcript_file = …/flowx-output/vibe-transcripts/exec-2151-Impl5.json
键数 = 14 | 有 transcript 巨字段 = False
在 workdir 外 = True | 文件名含节点ID = True
文件存在 = True | 条数 = 6
落盘日志行 = ['[pi-vibe-coding] transcript 落盘: …（6 条 / 255 字符）']
```

### 7.3 组件构建幂等（本批不改 UI）

```console
$ md5sum nodes/pi-vibe-coding/ui/node-widget.js
d4b8f64d07e3e2983744c87259cb5c33  nodes/pi-vibe-coding/ui/node-widget.js
$ python3 nodes/pi-vibe-coding/ui/build.py
built …/nodes/pi-vibe-coding/ui/node-widget.js (132200 bytes)
$ md5sum nodes/pi-vibe-coding/ui/node-widget.js
d4b8f64d07e3e2983744c87259cb5c33  nodes/pi-vibe-coding/ui/node-widget.js     ← 未变
$ git status --porcelain nodes/pi-vibe-coding/ui/
（空）
```

### 7.4 grep 自检

```console
$ grep -n 'f"{name}.json"' nodes/pi-vibe-coding/main.py       # 旧「只按执行/会话 ID 命名」
（无输出）
$ grep -n "def transcript_dir\|def transcript_file_name\|def transcript_file_path\|def write_transcript_file" nodes/pi-vibe-coding/main.py
630:def safe_name(...) / 635:def _writable_dir(...) / 647:def transcript_dir(state)
671:def transcript_file_name(state) / 688:def transcript_file_path(state) / 693:def write_transcript_file(state, transcript, count=None)
$ grep -n "transcript 落盘" nodes/pi-vibe-coding/main.py
707:        log(f"transcript 落盘: {path}（{count} 条 / {len(transcript)} 字符）")
```

### 7.5 git

```console
$ git status --porcelain
 M nodes/pi-vibe-coding/flowx.json
 M nodes/pi-vibe-coding/main.py
?? docs/plans/pi-node-transcript-path.md
```

改动范围仅 `nodes/pi-vibe-coding/**` 与 `docs/plans/**`（无其它文件；未 push、未 import 节点）。

---

## 8. 迁移说明

- **旧记录已丢失，无法找回**：`exec-2151` 的 transcript 随 WT/WT2/WT3 的 worktree 删除而消失
  （同机 `2152/2153/2154` 的还能在未回收的 worktree 里看到）。本修复只对**今后**的执行生效。
- **旧文件名格式不再生成**：`<执行ID>.json`（如 `exec-2151.json`）不再产生；历史文件保持原样，
  回放读的是各节点自己的 `outputs.transcript_file`（= 当时的旧路径），若文件已被删则仍是 404 降级提示。
- **落到默认目录的第一次执行**会自动 `makedirs` 创建 `~/flowx-output/vibe-transcripts/`，无需手工建目录。
- **想换目录**：给节点 env 加 `VIBE_TRANSCRIPT_DIR=/abs/dir`（注意：若不在 Studio `media roots` 内，
  回放会降级为路径提示；`media roots` 目前含 `~/flowx-output`、`~/flowx-input`、`~/flowx-e2e-out`、
  `~/workspace/...`、`.flowx-studio/media-cache`）。
- **清理由用户负责**：目录会随执行数增长（每个节点一份，最多 `OUT_MSGS=100` 条 / `OUT_CHARS=800K` 字符）。
  建议按需清理旧执行，例如 `ls -t ~/flowx-output/vibe-transcripts | tail -n +200 | xargs -I{} rm -f ~/flowx-output/vibe-transcripts/{}`。

---

## 9. 风险与已知边界

| # | 风险 | 影响 | 缓解 |
|---|---|---|---|
| 1 | `VIBE_TRANSCRIPT_DIR` 指到白名单外 | 回放只能看到路径提示（403/404 降级） | 运行期/日志/文件本身都不受影响；文档已注明优先用 `~/flowx-output` 下 |
| 2 | 同执行同节点重跑 | 覆盖自己的旧文件 | 有意保留（路径可预测）；跨节点不再互相覆盖 |
| 3 | 目录不可写 | 兜底到 worktree 内（回放可能失效） | 双重 warn（目录级 + 兜底级）；写盘失败仍只返回空串，节点不失败 |
| 4 | `count=-1` | 极端情况下 `json.loads` 失败时日志显示「-1 条」 | 仅影响日志文本；正常路径由 `emit_outputs(len(msgs))` 直接给准确条数 |
| 5 | 磁盘增长 | 每执行每节点一文件 | 单文件上限 `OUT_MSGS=100` 条 / `OUT_CHARS=800K` 字符（与 1.5.0 一致） |
| 6 | 回放缓存 | 同 execution 重跑后前端仍用旧缓存（1.5.0 既有行为） | 刷新页面或点「重试」；本批不改 UI |

---

## 10. 部署提醒

- `flowx.json` 版本升到 **1.6.0**，需在 Studio **重新 import 节点包（`--overwrite`）** 才会生效；
  本批次按纪律**未执行** `flowx-studio node import`（由后续批次统一部署）。
- 部署后首条执行的日志里应出现
  `transcript 落盘: …/flowx-output/vibe-transcripts/exec-<ID>-<节点ID>.json（N 条 / M 字符）`；
  回放态卡片应能直接显示完整对话（不再 404）。

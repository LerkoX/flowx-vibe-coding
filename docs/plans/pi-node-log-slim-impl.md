# pi-vibe-coding 日志精简（方案 A）+ git-worktree commit 修复（exec-2151 / 第二批实施）

> 依据：用户反馈「日志输出量是不是太大了，pi 节点的具体 ai 执行过程不需要穿出来做返回值」，
> 采用**方案 A（彻底）**：transcript 不再作为节点输出，落盘到 `.pi-vibe/transcripts/`；
> tool_stats 只留计数汇总。上一批改动见 `pi-node-ui-impl.md`（基线 1.3.0）。

## 1. 改动清单（带行号）

### nodes/pi-vibe-coding/main.py

| 位置 | 改动 |
|---|---|
| 模块 docstring（22-25 行，新增条目） | 「对话记录不进节点输出……transcript_file 路径；tool_stats 只留计数汇总」行为说明 |
| 常量区（70-75 行） | `OUT_MSGS`/`OUT_CHARS` 注释改为「落盘 transcript 文件」口径（值不变：100 条 / 800K 字符，超限仍由减半丢弃循环兜底） |
| `State.tool_stats()`（281-296） | **移除 `"recent": log_entries[-20:]`**——逐次调用明细就是 AI 执行过程且体积大（20 条 × args≤1200 ≈ 26KB），跟着 outputs 进执行日志；只留 `{total, skills, mcp, builtin}`。桥 `/state` 与节点输出共用本结构，UI 从未读过 recent（已 grep 实证），零回归面 |
| `transcript_file_path()`（570-581，新增） | 落盘路径 `<workdir>/.pi-vibe/transcripts/<执行ID或会话ID>.json`：名字优先 `FLOWX_WORKFLOW_ID`（flowx-studio 中为 exec-<ID>，同执行重跑覆盖旧文件、路径可预测），回退 pi 会话 ID，再回退时间戳；非 `[A-Za-z0-9_.-]` 字符替换 `_` 并截 120 字符 |
| `write_transcript_file()`（583-597，新增） | 方案 A 落盘：同样的压缩 JSON（与旧 outputs.transcript 完全同源同构）写文件；目录不存在则创建（`.pi-vibe` 已在 .gitignore，不污染仓库）；**写盘失败只置空串 + `log("⚠️ transcript 落盘失败（不影响节点结果）")`，绝不让节点失败**；成功打一行普通日志（路径 + 字符数） |
| `emit_outputs()`（599-647） | 压缩逻辑不变；fields **删 `transcript` 键、加 `transcript_file`**（599-647，字段见 633 行） |

### nodes/pi-vibe-coding/ui/src/widget.js（bundle 已重建）

| 位置 | 改动 |
|---|---|
| 头部注释（数据通道段，~30-37） | 说明 1.4.0 起 outputs 无 transcript，回放态走降级提示 |
| `outputMessages()`（删除） | 原 `JSON.parse(outputs.transcript)` 无数据源，整体移除 |
| `transcriptRecordPath()`（434-438，新增） | 降级提示路径：`outputs.transcript_file`，缺省回退 `outputs.session_dir` |
| `transcriptNotice()`（441-463，新增） | 弹窗降级提示：`💬 实时对话仅运行期可见；完整记录：` + 路径（等宽字体、`user-select:all` 单击全选可复制、`text-overflow:ellipsis` 过长省略、title 悬停全文）；无路径时给斜体占位说明 |
| `messages()`（465-469） | 运行期数据源（桥 + liveMessages）**零改动**；回放态返回空列表，由降级提示接管 |
| `info().total`（480） | 回放态改 `null`（outputs 已无 transcript，不再知道消息条数） |
| `render()` statsLine（637-638） | `total` 为 null 时省略「N 条消息」，只报工具调用/轮数（回放态不显示误导性的「0 条消息」） |
| `renderMini()`（722-748） | 空消息态：running 仍显示「等待 pi 响应…」；回放态显示 `💬 实时对话仅运行期可见`（734 行）——**不再显示空聊天流**。提示行（740-748）：回放态改显落盘路径（等宽/省略/title 全文，`stopPropagation` 保证选中路径不触发打开弹窗），否则维持「点击打开对话窗口」 |
| `renderModalMessages()` 空态（1065-1075） | running → 维持「暂无对话记录」；回放态 → `transcriptNotice()`（1070 行） |

**运行期行为零变化自查**：桥发现/轮询（discover/pollState）、实时聊天流（messages 走 liveMessages）、工具块点击弹窗（openToolDetail）、模型行（modelDisplay live 优先）、迷你预览气泡（有消息时路径不变）、结论区（conclusionText 读 outputs.conclusion/summary，未动）、`unmount` 清理——均未触碰。

**回放态健壮性自查**：messages 为空 → renderMini/renderModalMessages 走空态分支不报错；`info().total=null` 被 `!= null` 守卫；transcriptRecordPath 对 undefined outputs 容错（`cur.outputs || {}`）；marked/DOMPurify 渲染路径不依赖 transcript。

### nodes/pi-vibe-coding/flowx.json

- `version` 1.3.0 → **1.4.0**（第 5 行）
- description（第 4 行）：「画布组件实时展示对话 transcript」→「运行期实时展示对话流……对话记录落盘到 .pi-vibe/transcripts/<执行ID或会话ID>.json（不占执行日志），节点输出 transcript_file 路径供查阅，回放态画布显示落盘路径提示」
- outputs：**删 `transcript`**，**加 `transcript_file`**（135-138 行，type string，描述「完整对话记录文件（JSON），日志中不再输出……写盘失败时为空串」」）
- tool_stats 输出描述：删 `recent:[最近20条调用]`，注明「仅计数汇总，无逐次调用明细」

### nodes/pi-vibe-coding/mock.py

- docstring：声明与 1.4.0 emit_outputs 同构（无 transcript 键、带 transcript_file 假路径、tool_stats 无 recent）
- 假对话列表改名 `convo`（仅用于拼 summary/conclusion 文本，**不再序列化进输出**）；工具条目保留结构真实感
- tool_stats 删 `"recent": []`
- fields：删 `transcript`，加 `"transcript_file": <workdir>/.pi-vibe/transcripts/mock-01a08d53.json`（假路径，预览回放态降级提示的路径渲染）

### nodes/git-worktree/main.py（需求 B：commit 真 bug）

| 位置 | 改动 |
|---|---|
| 模块 docstring（commit 语义段） | 说明 .pi-vibe 靠 .gitignore 天然排除，不能用 pathspec 排除（git add 对被 ignore 的显式 pathspec 报错，exec 2151 实锤） |
| `worktree_dirty()`（95-99） | `git status --porcelain -- . :!.pi-vibe` → **`git status --porcelain`**：.pi-vibe 被 ignore 时 status 本就不显示它（临时仓库实证两命令输出一致）；与 add 同口径 |
| `do_commit()`（109-115） | `git add -A -- . :!.pi-vibe` → **`git add -A`**（不加 `-f`）：gitignore 天然排除 .pi-vibe；注释说明旧命令失败机理 |

create/remove/rollback 逻辑零改动（rollback 的 `clean -e .pi-vibe` 保留——那是 clean 的排除参数不是 pathspec，无此 bug）。

### nodes/git-worktree/flowx.json

- `version` 1.2.0 → **1.2.1**（第 5 行）
- description：commit 段补「.pi-vibe 会话目录靠 .gitignore 天然排除，不用 pathspec 排除以免 git 报 ignored paths 错误」；rollback 段措辞精确化（`clean -e .pi-vibe` 保留会话目录）

## 2. 日志体积前后对比估算

引擎把每个 output 打一行进 execution logs，单节点日志增量 ≈ outputs 总字符数：

| 项 | 旧（1.3.0） | 新（1.4.0） |
|---|---|---|
| transcript 输出行 | **最坏 800,000 字符**（1.3.0 上限；用户描述的 40 万对应 1.2.0 的 400K 上限。单条工具条目放宽到 args≤1200+text≤4000 后 100 条现实可达 530K~640K） | 0（进文件） |
| tool_stats | 计数汇总 + recent 20 条明细 ≈ **26,000 字符** | 仅计数汇总 ≈ 200~2,000 字符 |
| summary / conclusion | ≤2,000 / ≤5,000 | 不变 |
| 其余（路径/ID/命令等杂项） | ~500 | ~600（多 transcript_file 路径） |
| **outputs 合计** | **典型 ~40K，最坏 ~833K**（单节点日志几十 KB 起步，实测已致日志工具解析失败） | **典型 ~3-4K，上限 ~9.5K**（约 85~100 倍缩减） |

功能测试实测（4 条消息小会话）：outputs 总字符 **510**，transcript 文件 415 字符。
执行日志中的 transcript 巨行彻底消失，只新增一行普通日志：
`[pi-vibe-coding] transcript 已落盘: <workdir>/.pi-vibe/transcripts/exec-<ID>.json（N 字符）`。

## 3. 自检（真实执行记录）

```bash
python3 nodes/pi-vibe-coding/ui/build.py
# → built .../ui/node-widget.js (122558 bytes)

python3 -m py_compile nodes/pi-vibe-coding/main.py nodes/pi-vibe-coding/mock.py \
  nodes/git-worktree/main.py                          # 通过
python3 -c "import json; json.load(open('nodes/pi-vibe-coding/flowx.json')); \
  json.load(open('nodes/git-worktree/flowx.json'))"   # 通过
```

grep 验收（全部符合预期）：

```
ui/node-widget.js 含「实时对话仅运行期可见」: 2 处        ✓
main.py / mock.py / flowx.json 含 '"transcript"' 输出键: 0 处 ✓（grep rc=1）
widget src/bundle 读 outputs.transcript: 0 处            ✓
src=bundle 符号一致: transcriptNotice 2/2 · transcriptRecordPath 3/3 ✓
nodes/git-worktree/main.py 含 ":!.pi-vibe": 0 处          ✓（grep rc=1）
outputMessages 残留: 0 处                                 ✓
```

widget.js 结构配平（Termux 无 node，剥字符串/注释/正则后）：
`{} 195/195`、`() 557/557`、`[] 53/53` 全配平。

**main.py 功能级测试**（模拟 State 驱动 emit_outputs，14 键输出 + 落盘 + 失败路径，全部通过）：

- 输出键 = 14 个，**无 transcript**，有 `transcript_file`（= `<tmpwd>/.pi-vibe/transcripts/exec-TEST99.json`，FLOWX_WORKFLOW_ID 优先级正确）
- 文件存在且内容 = 压缩 JSON 数组（4 条、durationMs 保留）
- `tool_stats` = `{total:2, skills:{foo:1}, builtin:{bash:1}}`，无 recent
- outputs 总字符 510（体积对比实测锚点）
- 只读 workdir（chmod 555）写盘失败：输出含 `⚠️ transcript 落盘失败（不影响节点结果）`、`transcript_file=""`、**不抛异常节点不失败**

**mock.py**：输出块 14 键无 transcript、`transcript_file` 指向假路径
`<workdir>/.pi-vibe/transcripts/mock-01a08d53.json`，tool_stats 四键。

**git-worktree 节点级验证**（临时仓库 `~/.flowx-probe/tmpgit/`，.pi-vibe 已 gitignore）：

```bash
# 复现旧 bug（命令与输出）：
git add -A -- . ':!.pi-vibe'
# The following paths are ignored by one of your .gitignore files:
# .pi-vibe
# hint: Use -f if you really want to add them.
# rc=1（exec 2151 Ckpt 失败同源）

# 新命令（有改动 + .pi-vibe/transcripts 新文件在场）：
git add -A && git commit -m "ckpt: fix-test"     # rc=0，仅 c.txt 入库，git ls-files | grep -c pi-vibe → 0

# 走节点本体（env 注入，与流水线同路径）：
WORKTREE_ACTION=commit WORKTREE_PATH=~/.flowx-probe/tmpgit WORKTREE_MESSAGE="ckpt: fix-test" \
  FLOWX_NODE_ID=CkptTest python3 nodes/git-worktree/main.py
# → status: committed, rc=0；git show --stat: 仅 1 file changed（c.txt），.pi-vibe 未入库
# 无改动复跑 → status: clean（幂等），rc=0
```

附：dirty 判定等价性验证——临时仓库里 `git status --porcelain`（无 pathspec）与旧命令
`git status --porcelain -- . :!.pi-vibe` 输出逐字节一致（均为 ` M b.txt`；ignored 的
.pi-vibe 本就不显示），`worktree_dirty()` 行为不变。

## 4. 风险与遗留

1. **transcript 文件保留策略**：按执行 ID 命名，同一执行重跑（continue --from）覆盖旧文件——保留「最新一次」而非历史；需要历史时用会话目录（.pi-vibe/sessions/ 仍全量保留）。文件无清理机制，长跑仓库会缓慢累积（单文件 ≤800K，量级可接受；如需可后续加保留条数）。
2. **worktree 未 ignore .pi-vibe 的仓库**：若用户仓库忘记把 .pi-vibe 加 .gitignore，`git add -A` 会把会话目录吞进检查点（旧 pathspec 版能防这种场景但代价是 ignore 场景下直接崩）。已按任务要求采用「gitignore 是约定契约」的口径，flowx.json description 有提示；vibe 编排仓已 ignore（本仓 .gitignore 实证）。
3. **回放态看不到聊天流**（方案 A 的既定代价）：历史执行只剩 conclusion + 统计 + 落盘文件路径；要看过程只能 `cat` transcripts 文件或终端 `resume_command` 接管。mock 预览同样只演示降级态。
4. **`i.total=null` 的显示差异**：回放态 statsLine 不再显示「N 条消息」（数据源没了），只显示工具调用/轮数；运行期与刚结束（桥曾在线）不受影响。
5. **旧执行回放**（1.3.0 及以前的历史快照 outputs 里仍有 transcript）：新 widget 不再读取该键——旧历史执行回放也显示降级提示（路径取不到 transcript_file 则回退 session_dir，仍可指路到会话目录；会话目录里是 pi 原生会话文件）。属预期降级，无报错。
6. **未部署**：按任务要求未执行 `flowx-studio node import`（部署由主编排负责）、未 git commit（检查点节点负责）。⚠️ 部署注意：pi-vibe-coding 1.4.0 与 git-worktree 1.2.1 两个节点包都要重新 import（nodeRef 按版本号钉的流水线需同步引用版本）；导入后画布 F5 刷新。

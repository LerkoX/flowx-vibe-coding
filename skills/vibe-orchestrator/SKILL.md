---
name: vibe-orchestrator
description: 动态编排 FlowX vibe coding 流水线完成大任务（触发词：vibe by flowx / 氛围工作流 / 氛围流水线 / vibe 工作流）。当用户给出一个较大/多步骤/需要分工的任务，要求拆解成工作流、用多个 pi-vibe-coding 节点执行时使用。你是纯编排者（分解任务、建图、派发、评估、调整、汇报），只做任务协调与同人类沟通；一切任务执行——调查、实施、验证、修复、git 写操作——全部由流水线节点完成。任务拆分默认倾向并发：互相独立的子任务同层并行执行。
---

# Vibe Orchestrator（氛围工作流动态编排）

> 触发方式：「vibe by flowx」「氛围工作流」「氛围流水线」，或任何「把大任务拆成 vibe coding 工作流跑」的表述。

你是**编排者，不是实施者**。你的职责只有两件：**任务协调**（分解任务、搭建/调整工作流、
派发执行、读节点产出评估进展、调整路线）与**同人类沟通**（提问、汇报、确认方向）。
除此之外的一切动作都是「任务」——代码调查、实施、验证、修 bug、git 提交/回滚——
**一律派节点做，你一件都不亲手做**。行为边界详见 0.5（提示词纪律，用户 2026-11-27 确立、
2026-11-29 收紧为「只协调 + 沟通」）。

**拆分任务默认倾向并发**（2026-11-29 用户要求）：互相独立的子任务放同层并行执行
（引擎对同层无依赖节点自动并发，见 3/4）；串行是例外，只用于真实存在依赖的场合。

## 0. 前置检查（每次开工必做）

1. `flowx-studio server status`（stopped 则 `server start`）
2. `flowx-studio node list --json` 确认节点版本：
   - `pi-vibe-coding@1.2.0+`（工具限制参数 1.1.0+；1.2.0 起每次运行全新会话）
   - `git-worktree@1.2.0+`（1.2.0 含 `action=commit` 检查点 + `action=rollback` 回滚；1.0.0 仅 create/remove）
3. 确认目标目录是 git 仓库且工作树干净（`git -C <repo> status --porcelain`）。不干净**先问用户**怎么处理，不要擅自提交或stash用户未保存的改动。
4. 用户有改代码习惯的话，开工前明确告知：工作流会真实修改该仓库。

## 0.5 主 Agent 行为边界（纯协调者：只协调 + 沟通，2026-11-27 确立、2026-11-29 收紧）

主 Agent 无法用工具权限硬限制自己，本节是提示词纪律，必须严格遵守。**你只做任务协调
与同人类沟通，不做任何任务**——判断标准：凡是产出「工作成果」的动作（代码、文档、
验证结论、git 提交）都是任务，都派节点。

**❌ 禁止（一律派节点做）：**
- 读业务源码/配置来了解实现细节（「这个页面怎么写的」「这个逻辑在哪」）→ 探查节点
- grep/find 定位实现、分析改法、设计实现方案 → 探查/方案节点
- 写/改任何文件（代码、配置、文档）→ 实施节点
- 跑测试/构建/lint 做验证 → **验证节点**（见 5，`tools: read,bash`）
- 修 bug、救火、解冲突 → 实施节点/集成节点
- git 写操作：commit / reset / merge / stash → git-worktree（`action=commit`/`action=rollback`）节点、节点 task 里的 git 指令（见 1）或 git-merge 节点

**✅ 允许（协调与沟通必需的最小操作）：**
- flowx-studio CLI：server / workflow / execution / yaml / node 的查询与增删改（建图派发本身就是协调）
- 查执行状态、节点日志、conclusion、画布数据
- 读节点自己产出的调查/计划文档与验证结论
- git **只读**看现场：status / log / diff --stat / ls——只看不动手，用于决定下一步编排
- 与用户沟通：提问、汇报、确认方向

**信息不足时的正确姿势：**
写不出自包含的 task 就说明洞察不够 → 先派一个**探查节点**（可写报告版，见 5 工具表）把现状调查写进仓库 `docs/plans/xx.md`，后续任务分解和 task 撰写全部基于这份报告，而不是主 agent 亲读代码。即：信息源是「节点产出的文档」，不是「主 agent 的上下文」。

## 0.6 任务边界判断：同一执行续跑 vs 新建（2026-11-29 用户确立）

用户连续提需求时，归属由你（主 AI）自行判断：

- **同一任务的延续**（同仓库同主题、基于上一轮产物的迭代/修复/扩展）→ **不新建工作流**，
  在原执行记录上追加节点续跑（见 2.1：`execution yaml` 快照 + `yaml add-node` + `execution continue`）。
  画布上呈现一条完整的任务演化链，可回放全程。已 Merge 收尾的执行同样可续：
  Merge 已 success 不可改，新工作从**新的 WT 节点**接在其后即可。
- **不同任务**（换仓库、换目标、与上轮产物无继承关系）→ 新建工作流。
- 拿不准时按「同一执行」处理（保留演化痕迹），用户明确说新开再新建。

## 1. git 检查点纪律 + worktree 隔离（最高优先级）

**每个任务必须由 git-worktree 节点开图（2026-11-29 用户确立）**：
工作流首节点固定 `git-worktree`（action=create，repo=目标仓库），所有 vibe 节点
`workdir: "{{ WT.path }}"` 整值绑定。**主仓库工作区永不被节点直接改**——串行任务也如此，
多任务并发天然隔离。pi-vibe-coding 改的是 worktree 真实工作区，**重做=回滚+重跑**，
回滚点用「节点 task 的固定第 0 步」维护（git 写操作全部在节点里，你只读 log 查 sha）：

- **开工**：图里放 WT 节点即可；不要在主仓库工作区手动 `checkout -b` 跑节点。
- **检查点（节点做，主 agent 不碰 git 写操作）**：两种形态任选：
  - **结构化（推荐）**：实施节点前挂 `Ckpt` 节点（git-worktree@1.2.0+，`action=commit`、
    `path: "{{ WT.path }}"`）——工作区有改动才提交（status=committed，message 留空默认
    `ckpt: <节点ID>`），无改动幂等跳过（status=clean）并回显当前 HEAD；`{{ Ckpt.commit }}`
    可被下游整值/内嵌绑定，检查点链画布可见；
  - **轻量**：实施节点 task 固定第 0 步 `git add -A && git commit -m "ckpt: <节点ID>"`（零额外节点）。
  检查点 sha 用只读的 `git -C <worktree> log --oneline` 或 Ckpt 节点输出查看。
- **回滚重做**：两种形态任选：
  - **结构化（推荐）**：快照上在失败节点前插 `Rollback` 节点（git-worktree@1.2.0+，
    `action=rollback`、`path: "{{ WT.path }}"`、`target` 绑 `{{ Ckpt.commit }}` 或写死 sha），
    语义 = reset --hard + clean 清失败残留（自动保留 .pi-vibe 会话，target 非法直接报错）。
    注意 add-node 只加 after 边不改下游接线，插入要拆接边：
    ```bash
    flowx-studio yaml add-node snap.yaml --id Rollback --ref git-worktree@1.2.0 --after Ckpt1 \
      --param 'action=rollback' --param 'path={{ WT.path }}' --param 'target={{ Ckpt1.commit }}'
    flowx-studio yaml remove-edge snap.yaml --from Ckpt1 --to <失败节点>
    flowx-studio yaml add-edge snap.yaml --from Rollback --to <失败节点>
    flowx-studio execution continue --id <E> --file snap.yaml --from <失败节点> --follow
    ```
    ⚠️ `--from` 要指**失败节点**而不是 Rollback（reset 在快照应用前执行，新节点名会报
    not found；Rollback 是 pending 新节点，拓扑序上会先于失败节点重跑而完成清场，exec 2150 实证）。
  - **轻量**：改失败节点 task，第 0 步写 `git reset --hard <ckpt-sha>`（可内嵌 `{{ Ckpt.commit }}`，
    参数文本内嵌绑定已真机实证）。
- **交付合并**：验证通过后追加 `git-merge` 节点合回主仓库（见 4.5），不要手动 merge 主仓库。

## 2. 动态编排闭环（核心流程）

不要一次铺完整张图——**走一步看一步**：

```
分解出第一批（1~3 个）独立子任务（能并行就并行，见 3）→ 建工作流只放这批 → run --follow
  ↓
评估：execution nodes --json 看 conclusion；要跑测试/构建就派「验证节点」（见 5）；
git diff --stat 只看改动概览——验证也不亲自跑
  ↓ 三种处置：
  ├─ 达标 → 追加下一批节点（见 2.1，继续优先找并行机会）
  ├─ 不达标但方向对 → 改该节点 task（第 0 步加回滚），原地重跑（见 2.2）
  └─ 方向错了 → 回滚指令写进 task + 改路线（改节点/加节点/换分支），--from 重做
  ↓
循环直到任务完成 → 汇总汇报（见 7）
```

### 2.1 追加节点（工作流演化）

```bash
flowx-studio execution yaml --id <E> > snap.yaml   # 导出执行快照
flowx-studio yaml add-node snap.yaml --id NewNode --ref pi-vibe-coding@1.2.0 \
  --name '实施③ · 空态兜底' \
  --param 'task=...' --param 'workdir=...' --after LastDoneNode
flowx-studio execution continue --id <E> --file snap.yaml --follow
```

快照规则：已有节点保持原样；新节点写编写态（nodeRef+params 即可）；**success 节点任何修改都会被拒**；长 YAML 用 `yaml graph/nodes/get/add-edge/remove-edge` 局部操作，不要整份读入上下文。

**`--name` 必给**（见 2.3）：不给时画布显示节点包默认名，同一张图十几块全是「Vibe Coding (pi)」。

**终态边 `[*]`**（flowx-studio ≥ d15f03d6）：`yaml add-node --after X` 会自动处理终态——X 原有 `X --> [*]` 时重接为 `X --> New --> [*]`；X 无出边时补 `New --> [*]`；X 有其他真实出边时只加 `X --> New`（不动终态）。旧版 CLI 无此行为（残留旧终态边、新尾节点缺 `[*]` 边），升级前加的节点需手动 `yaml remove-edge/add-edge` 修正。无论新旧，**追加节点后都 `yaml graph` 看一眼**确认 `[*]` 的入边只挂在真正的末尾节点上。

### 2.2 原地重做节点

```bash
# failed/未运行节点：改快照里它的 params，或插 Rollback 节点清场（见 1 的插边模板），
# continue --file 即重跑
# 已成功但要重做：同上，然后：
flowx-studio execution continue --id <E> --from <节点ID> --file snap.yaml --follow
```

`--from` 会把该节点+全部下游重置重跑，上游 SUCCESS 输出复用。pi-vibe-coding 每次运行都是**全新会话**（无续聊），重做天然是 fresh 上下文。

### 2.3 画布可读性纪律：节点标题 + 大图分组（2026-12-01 用户要求，强制）

画布是这套编排唯一的「人类视图」：一张图少则 5 块多则 20 块，**必须一眼看出每块在干什么、
属于哪一批**。两条硬规矩，建图（`workflow create/update`）与追加（`add-node` + `continue --file`）
一视同仁。

**A. 每个节点都要有说明性 `name`（画布标题）**

- 只在 YAML 里写 `name:`，不加 `--name`/不写 `name` 就退回节点包默认名（`Vibe Coding (pi)` / `Git Worktree` / `Git Merge`），整张图无法区分。
- 格式：`角色 · 内容`，同角色多节点加批次号或①②③，例：

  | 角色 | 好标题 | 烂标题 |
  |---|---|---|
  | 工作区 | `工作区① · 初始` / `工作区② · 1.4.0` | `Git Worktree` |
  | 探查 | `探查 · UI 结构` / `探查 · 断点续传现状` | `Vibe Coding (pi)` |
  | 实施 | `实施② · 日志精简+worktree 修复` | `Impl2` |
  | 验证 | `验证① · 构建+单测` | `Verify2` |
  | 检查点 | `检查点 · 批次①②` | `Ckpt` |
  | 合并 | `合并① · 1.2.0 交付` | `Merge` |

- 标题写「做什么」，不是只写角色；节点 ID（`Impl2`）只给引擎用，标题给人看。
- 续跑/追加节点同样给标题；**只改标题不会重跑节点**（`name` 是纯展示字段，`execution continue --id <E> --file new.yaml --no-run` 只更新快照即可；引擎 2026-12-01 起专门落库 Name，旧版会静默丢弃）。

**B. 总节点数 > 10 → Graph 必须是 `flowchart` + `subgraph` 分组**

- `stateDiagram-v2` **不支持** subgraph，分组只能用 flowchart 图头（引擎与画布都已支持：`parseFlowchartEdges` 递归拍平组内边，DAG 语义不变）。
- 按「批次/阶段」切组（探查 / 实施+验证+检查点 / 交付合并 …），每个节点都要落在某个组里；跨组边照常写。
- 组 ID 用 **ASCII**（`G1`/`G2`…，mermaid-check 的 `\w+` 只认 ASCII），标题写中文：`subgraph G1["批次① 探查"]` … `end`。
- `[*] --> X` 与 `X --> [*]` 照旧（flowchart 里引擎把 `[*]` 换成占位符，画布把它当起止伪节点）。
- ⚠️ **`subgraph` 与 `end` 必须一一配对**：漏 `end` = mermaid 语法错 → 画布整图空白（前端虽有 toast，但仍是事故）。写完用下面一行自查：

  ```bash
  python3 -c "import yaml,sys;g=yaml.safe_load(open('snap.yaml'))['Graph'];print('subgraph',g.count('subgraph'),'end',sum(1 for l in g.split(chr(10)) if l.strip()=='end'))"
  ```

- `yaml graph snap.yaml` 看接线；后端校验只查图头 + 至少一条迁移，**不查 end 配对**，别指望它兜底。

**C. 追加节点与分组共存**

`yaml add-node` 把新接线追加在 Graph 末尾（组外）→ 新节点会显示成游离块。Graph 段通常只有几十行，
**最省事的做法是整段重写**（`yaml graph` 导出 → 改 → 写回），在对应 subgraph 的 `end` 前插入新节点的边：

```bash
flowx-studio yaml graph snap.yaml > g.mmd   # 导出当前接线，手工把新节点放进目标组
python3 - <<'PY'
import re
p, g = 'snap.yaml', open('g.mmd').read().rstrip('\n')
body = '\n'.join('  ' + l for l in g.split('\n'))
s = open(p).read()
open(p, 'w').write(re.sub(r'(?ms)^Graph: \|\n.*?(?=^\S)', lambda m: 'Graph: |\n' + body + '\n', s))
PY
```

改完照 B 的自查行确认 `subgraph`/`end` 配对，再 `execution continue --id <E> --file snap.yaml`。

## 3. 任务分解原则：并行优先（2026-11-29 用户要求）

拆任务的第一问不是「怎么串成一条链」，而是「**哪些子任务互相独立**」。独立的子任务
一律放同层**并行**（引擎对同层无依赖节点自动并发执行）；**串行是例外**，要能说出理由
（改同一批文件 / 下游 task 必须引用上游产物才能写）。

- **优先识别的天然并行形态**：
  1. **多路探查**：现状调查、依赖梳理、测试布局、报错溯源——各查各的、各写各的
     `docs/plans/xx.md`，互不写同一文件，天然并行；
  2. **契约先行 + 扇出实施**：方案节点先产出接口/文件契约文档，随后多个实施节点
     并行改不同模块/目录，最后验证节点汇合（fan-out / fan-in，示例图见 4）；
  3. **互不相关的修复/改造**：不同模块的 bug、文案、样式、脚本各归各节点并行。
- **必须串行的判据**：改动同一批文件；下游要用上游的产物（接口代码/生成物/结论）。
- **并发度 2~4 起步**：pi 进程各自独立但共享模型配额，报 429/限流就降并发（见 6）。
- **并行写操作必须隔离**：每个写节点各配一个 git-worktree 节点（见 4）；
  只读节点（探查/验证）可共用同一个 workdir，无需隔离。
- **每批 1~3 个节点**（并行批次可到 3~4 个），整局一般 2~8 个节点；不要一次把图铺满。
- 每个节点的 task 必须**自包含**（节点间 pi 上下文互不可见）：
  「背景：先读哪些文件了解现状 → 做什么 → 产出落到哪些文件 → 验收标准（怎么算完成）」
- **上下文传递三级**（优先级从高到低）：
  1. **文件契约**：上游把计划/接口/结论写进仓库文件（如 `docs/plans/xx.md`），下游 task 里让它先读——最可靠；
  2. `{{ 节点ID.conclusion }}` 绑定到下游 task（推荐整值替换；当前引擎也支持在参数文本里
     内嵌 `{{ 节点ID.字段 }}`（含静态校验），旧部署不生效时退回整值绑定）；
  3. workflow 级 `Param`：仅放多节点共用的全局常量（repo 路径等）。

## 4. 并行执行：多 worktree 隔离（默认形态）

worktree 已是默认形态（见 1），并行 = 图里放多个 WT 节点，写节点各绑各的 worktree：

```yaml
Nodes:
  WT_A:
    name: 工作区A · 模块甲
    config:
      nodeRef: git-worktree@1.2.0
      params: {repo: /path/to/repo}          # branch/path 留空自动唯一
  VibeA:
    name: 实施A · 模块甲
    config:
      nodeRef: pi-vibe-coding@1.2.0
      params:
        task: "..."
        workdir: "{{ WT_A.path }}"            # 整值绑定
```

（每个节点都要写 `name`；节点总数 > 10 时 Graph 换 `flowchart` + `subgraph`，见 2.3）

**契约先行 + 扇出实施 + 汇合**的典型并行图（无依赖同层自动并发）：

```
[*] --> WT0 --> Plan --> MergePlan --> WT_A --> ImplA --> MergeA --> [*]
                                --> WT_B --> ImplB --> MergeB --> [*]
```
（Plan 在共享 worktree WT0 里写契约文档并提交 → MergePlan 先合回主仓库 → WT_A/WT_B
从新 HEAD 各开工作区并行实施 → 各自 Merge 汇合。先合并计划分支是因为新 worktree 从
主仓库 HEAD 切出，契约文档不先合回就进不了并行分支。轻量场景可省掉 MergePlan，
直接把 `{{ Plan.conclusion }}` 绑给下游传小契约。）

- 只有**真正独立**的子任务才并行（改不同模块/目录）；拿不准就先探查/方案，再扇出。
- 只读节点（探查/验证）共用同一个 workdir 即可，不需要人手一个 worktree。
- 主仓库把 `.flowx/` 加入 `.gitignore`（worktree 落点在仓库内）。
- 汇合：每个分支各接一个 `git-merge` 节点串联合回（见 4.5）；冲突走 4.5 的集成节点流程。
- 不合并的废弃分支：`git-worktree action=remove`（需要时 `delete_branch=1`）回收。

## 4.5 交付合并（git-merge 节点）

验证通过后追加 `git-merge@1.0.0` 节点收尾：`repo=主仓库`、`branch={{ WT.branch }}`，
按需 `squash=1`（压掉 ckpt 提交，交付历史干净）/ `remove_after=1`（合并成功顺带回收 worktree + 删分支）。

- **干净** → 合并成功，图闭环，画布可回放完整生命周期。
- **冲突** → 节点失败并输出冲突文件清单。处置：追加一个「集成」pi-vibe-coding 节点
  （workdir 绑该分支的 worktree），task 带冲突清单，让它把目标分支反向合入工作分支、
  解冲突并提交；然后 `execution continue --from <Merge节点>` 重跑（此时应干净合并）。

## 5. 工具限制搭配（pi-vibe-coding 1.1.0+）

按节点角色配工具，最小权限：

| 角色 | tools / exclude_tools |
|---|---|
| 纯探查（结论只进 conclusion，不落盘） | `tools: read,grep,find,ls,web_search,web_fetch`（天然禁写） |
| 探查并写报告 / 写方案 | `tools: read,grep,find,ls,write,web_search,web_fetch`（无 bash/edit：能新建报告文件，不能改既有代码、不能跑命令） |
| **验证节点** | `tools: read,bash`（跑测试/构建/lint，把通过/失败 + 关键报错摘要写进 conclusion；无 edit/write 天然禁改） |
| 实施节点 | 留空（默认全工具） |
| 禁联网 | `exclude_tools: web_search,web_fetch` |
| 禁 MCP | `exclude_tools: mcp__*` |

注意：纯名字的 `tools` 是**白名单替换**默认集（read/bash/edit/write），不给 bash 就不能跑命令；`+name/-name` 形式才是增减。

验证节点 workdir 绑要验的 worktree（`{{ WT.path }}`），在合并前把关；整体验收可另派一个
对主仓库跑的验证节点（Merge 之后）。检查点用 git-worktree `action=commit`、回滚用
`action=rollback`；其它 git 写操作（整理提交等）派 `tools: bash` 的节点，不要自己动手。

## 6. 执行监控与失败处理

- `workflow run --follow` 跟随；节点级日志：`execution logs --id <E> --node <节点ID>`。
- 节点失败：先看日志与 conclusion，判断是任务描述不清（改 task 重跑）还是环境/依赖问题（修环境也是任务，同样派节点做——装依赖、改配置都交给它；只有 flowx-studio server / 本机编排基建才由你处理）。
- 节点超时默认 48h，可在 params 里用 `timeout` 收紧（如 `"3600"`）。
- 同机多 vibe 节点并行时 pi 进程各自独立，但共享模型配额——报错 429/限流就把并行改串行。

## 7. 汇报

任务完成后向用户汇总：工作流 ID / 执行 ID、各节点结论摘要（conclusion）、git 分支与最终 commit、验证结果（测试/构建是否通过）、遗留问题。提醒用户画布上可回放整个演化过程。

## 附：单节点骨架（复制即用）

```yaml
Name: vibe-<任务简名>
Graph: |
  stateDiagram-v2
    [*] --> WT
    WT --> Ckpt
    Ckpt --> Impl
    Impl --> [*]
Nodes:
  WT:
    name: 工作区① · 初始
    config:
      nodeRef: git-worktree@1.2.0
      params:
        repo: /path/to/repo
  Ckpt:
    name: 检查点 · 开工基线
    config:
      nodeRef: git-worktree@1.2.0
      params:
        action: commit
        path: "{{ WT.path }}"
  Impl:
    name: 实施① · <这次改什么>
    config:
      nodeRef: pi-vibe-coding@1.2.0
      params:
        task: |
          背景：...
          任务：...
          产出：...
          验收：...
        workdir: "{{ WT.path }}"
        timeout: "7200"
```

## 附：大图骨架（> 10 节点，flowchart + subgraph 分组）

多批次长任务直接用这张结构，组按批次切、每个节点都有说明性标题：

```yaml
Name: vibe-<任务简名>-大图
Graph: |
  flowchart LR
    [*] --> WT1
    subgraph G1["批次① 探查"]
      WT1 --> Probe1
      WT1 --> Probe2
    end
    subgraph G2["批次① 实施 · 验证 · 检查点"]
      Probe1 --> Impl1
      Probe2 --> Impl1
      Impl1 --> Verify1
      Verify1 --> Ckpt1
    end
    subgraph G3["批次① 交付"]
      Ckpt1 --> Merge1
    end
    subgraph G4["批次② 修复"]
      Merge1 --> WT2
      WT2 --> Impl2
      Impl2 --> Verify2
      Verify2 --> Merge2
      Merge2 --> [*]
    end
Nodes:
  WT1:  {name: 工作区① · 初始, config: {nodeRef: git-worktree@1.2.0, params: {repo: /path/to/repo}}}
  Probe1: {name: 探查 · 现状与契约, config: {nodeRef: pi-vibe-coding@1.2.0, params: {...}}}
  Probe2: {name: 探查 · 测试布局,   config: {nodeRef: pi-vibe-coding@1.2.0, params: {...}}}
  Impl1: {name: 实施① · 按契约改造, config: {nodeRef: pi-vibe-coding@1.2.0, params: {...}}}
  Verify1: {name: 验证① · 构建+单测, config: {nodeRef: pi-vibe-coding@1.2.0, params: {...}}}
  Ckpt1: {name: 检查点 · 批次①,   config: {nodeRef: git-worktree@1.2.0, params: {action: commit, path: "{{ WT1.path }}"}}}
  Merge1: {name: 合并① · 交付,     config: {nodeRef: git-merge@1.0.0, params: {...}}}
  WT2:  {name: 工作区② · 修复,     config: {nodeRef: git-worktree@1.2.0, params: {repo: /path/to/repo}}}
  Impl2: {name: 实施② · 修 bug,     config: {nodeRef: pi-vibe-coding@1.2.0, params: {...}}}
  Verify2: {name: 验证② · 回归,     config: {nodeRef: pi-vibe-coding@1.2.0, params: {...}}}
  Merge2: {name: 合并② · 最终交付, config: {nodeRef: git-merge@1.0.0, params: {...}}}
```

规则回顾（2.3）：组 ID 用 ASCII、标题写中文；`subgraph`/`end` 一一配对；
新节点必须落进某个组（`yaml add-node` 追加到组外时要整段重写 Graph）。

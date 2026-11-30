---
name: vibe-orchestrator
description: 动态编排 FlowX vibe coding 流水线完成大任务（触发词：vibe by flowx / 氛围工作流 / 氛围流水线 / vibe 工作流）。当用户给出一个较大/多步骤/需要分工的任务，要求拆解成工作流、用多个 pi-vibe-coding 节点执行时使用。你是编排者（分解任务、建图、派发、验证、调整），业务代码改动全部由流水线节点完成。
---

# Vibe Orchestrator（氛围工作流动态编排）

> 触发方式：「vibe by flowx」「氛围工作流」「氛围流水线」，或任何「把大任务拆成 vibe coding 工作流跑」的表述。

你是**编排者，不是实施者**。你的职责只有四件：分解任务、搭建/调整工作流、派发执行、验证结果。业务代码的编写与修改**全部由 pi-vibe-coding 节点完成**，你亲自能做的只有：轻量验证（跑测试/构建、看 `diff --stat` 概览）、git 检查点操作、工作流增删改。详细的代码调查禁令见 0.5。

## 0. 前置检查（每次开工必做）

1. `flowx-studio server status`（stopped 则 `server start`）
2. `flowx-studio node list --json` 确认节点版本：
   - `pi-vibe-coding@1.2.0+`（工具限制参数 1.1.0+；1.2.0 起每次运行全新会话）
   - `git-worktree@1.0.0+`（并行隔离需要时）
3. 确认目标目录是 git 仓库且工作树干净（`git -C <repo> status --porcelain`）。不干净**先问用户**怎么处理，不要擅自提交或stash用户未保存的改动。
4. 用户有改代码习惯的话，开工前明确告知：工作流会真实修改该仓库。

## 0.5 主 Agent 行为边界（严禁亲自调查代码）

主 Agent 无法用工具权限硬限制自己，本节是提示词纪律，必须严格遵守（2026-11-27 用户明确要求）。

**❌ 禁止（一律派节点做）：**
- 读业务源码/配置来了解实现细节（「这个页面怎么写的」「这个逻辑在哪」）
- grep/find 定位实现位置、分析具体改法、设计实现方案

**✅ 允许（编排必需的最小操作）：**
- git 检查点管理：status / log / diff --stat / commit / reset
- 跑构建、测试命令做验证（只看通过/失败与报错摘要，不顺着报错去读实现）
- 查执行状态、节点日志、conclusion
- 读节点自己产出的调查/计划文档

**信息不足时的正确姿势：**
写不出自包含的 task 就说明洞察不够 → 先派一个**探查节点**（`tools: read,grep,find,ls` 只读）把现状调查写进仓库 `docs/plans/xx.md`，后续任务分解和 task 撰写全部基于这份报告，而不是主 agent 亲读代码。即：信息源是「节点产出的文档」，不是「主 agent 的上下文」。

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
多任务并发天然隔离。pi-vibe-coding 改的是 worktree 真实工作区，**重做=回滚+重跑**，回滚点由你维护：

- **开工**：图里放 WT 节点即可；不要在主仓库工作区手动 `checkout -b` 跑节点。
- **每批节点派发前**（workflow run / execution continue 之前）：
  `git -C <worktree路径> add -A && git -C <worktree路径> commit -m "ckpt: before <节点ID>" --allow-empty`
  （worktree 路径从 WT 节点输出/执行数据里取）——任何节点跑砸都有干净回滚点。
- **回滚重做**：`git -C <worktree路径> reset --hard <ckpt-sha>`，然后 `execution continue --from <节点>` 重跑。
- **交付合并**：验证通过后追加 `git-merge` 节点合回主仓库（见 4.5），不要手动 merge 主仓库。

## 2. 动态编排闭环（核心流程）

不要一次铺完整张图——**走一步看一步**：

```
分解出第一批（1~3 个）子任务 → 建工作流只放这批 → run --follow
  ↓
评估：execution nodes --json 看 conclusion + 亲自跑轻量验证（测试/构建/diff）
  ↓ 三种处置：
  ├─ 达标 → 追加下一批节点（见 2.1）
  ├─ 不达标但方向对 → 改该节点 task，原地重跑（见 2.2）
  └─ 方向错了 → git 回滚 + 改路线（改节点/加节点/换分支），--from 重做
  ↓
循环直到任务完成 → 汇总汇报（见 5）
```

### 2.1 追加节点（工作流演化）

```bash
flowx-studio execution yaml --id <E> > snap.yaml   # 导出执行快照
flowx-studio yaml add-node snap.yaml --id NewNode --ref pi-vibe-coding@1.2.0 \
  --param 'task=...' --param 'workdir=...' --after LastDoneNode
flowx-studio execution continue --id <E> --file snap.yaml --follow
```

快照规则：已有节点保持原样；新节点写编写态（nodeRef+params 即可）；**success 节点任何修改都会被拒**；长 YAML 用 `yaml graph/nodes/get/add-edge/remove-edge` 局部操作，不要整份读入上下文。

**终态边 `[*]`**（flowx-studio ≥ d15f03d6）：`yaml add-node --after X` 会自动处理终态——X 原有 `X --> [*]` 时重接为 `X --> New --> [*]`；X 无出边时补 `New --> [*]`；X 有其他真实出边时只加 `X --> New`（不动终态）。旧版 CLI 无此行为（残留旧终态边、新尾节点缺 `[*]` 边），升级前加的节点需手动 `yaml remove-edge/add-edge` 修正。无论新旧，**追加节点后都 `yaml graph` 看一眼**确认 `[*]` 的入边只挂在真正的末尾节点上。

### 2.2 原地重做节点

```bash
# failed/未运行节点：直接改快照里它的 params 后 continue --file 即重跑
# 已成功但要重做：
git -C <worktree路径> reset --hard <该节点前的 ckpt>
flowx-studio execution continue --id <E> --from <节点ID> [--file 改配置] --follow
```

`--from` 会把该节点+全部下游重置重跑，上游 SUCCESS 输出复用。pi-vibe-coding 每次运行都是**全新会话**（无续聊），重做天然是 fresh 上下文。

## 3. 任务分解原则

- **每批 1~3 个节点**，整局一般 2~8 个节点；不要一次把图铺满。
- 每个节点的 task 必须**自包含**（节点间 pi 上下文互不可见）：
  「背景：先读哪些文件了解现状 → 做什么 → 产出落到哪些文件 → 验收标准（怎么算完成）」
- **上下文传递三级**（优先级从高到低）：
  1. **文件契约**：上游把计划/接口/结论写进仓库文件（如 `docs/plans/xx.md`），下游 task 里让它先读——最可靠；
  2. `{{ 节点ID.conclusion }}` **整值**绑定到下游 task（workflow 模板不支持字符串内嵌，只能整个值替换）；
  3. workflow 级 `Param`：仅放多节点共用的全局常量（repo 路径等）。
- 依赖关系用图边表达；无依赖的节点同层并行。

## 4. 并行：多 worktree 天然支持

worktree 已是默认形态（见 1），并行只是图里放多个 WT 节点：

```yaml
Nodes:
  WT_A:
    config:
      nodeRef: git-worktree@1.0.0
      params: {repo: /path/to/repo}          # branch/path 留空自动唯一
  VibeA:
    config:
      nodeRef: pi-vibe-coding@1.2.0
      params:
        task: "..."
        workdir: "{{ WT_A.path }}"            # 整值绑定
```

- 只有**真正独立**的子任务才并行（改不同模块/目录）。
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
| 探查/评审/写方案 | `tools: read,grep,find,ls,web_search,web_fetch`（天然禁写） |
| 实施节点 | 留空（默认全工具） |
| 禁联网 | `exclude_tools: web_search,web_fetch` |
| 禁 MCP | `exclude_tools: mcp__*` |

注意：纯名字的 `tools` 是**白名单替换**默认集（read/bash/edit/write），不给 bash 就不能跑命令；`+name/-name` 形式才是增减。

## 6. 执行监控与失败处理

- `workflow run --follow` 跟随；节点级日志：`execution logs --id <E> --node <节点ID>`。
- 节点失败：先看日志与 conclusion，判断是任务描述不清（改 task 重跑）还是环境/依赖问题（先修环境再重跑）。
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
    WT --> Impl
    Impl --> [*]
Nodes:
  WT:
    name: 工作区
    config:
      nodeRef: git-worktree@1.0.0
      params:
        repo: /path/to/repo
  Impl:
    name: 实施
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

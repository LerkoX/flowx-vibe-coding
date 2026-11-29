---
name: vibe-orchestrator
description: 动态编排 FlowX vibe coding 流水线完成大任务（触发词：vibe by flowx / 氛围工作流 / 氛围流水线 / vibe 工作流）。当用户给出一个较大/多步骤/需要分工的任务，要求拆解成工作流、用多个 pi-vibe-coding 节点执行时使用。你是编排者（分解任务、建图、派发、验证、调整），业务代码改动全部由流水线节点完成。
---

# Vibe Orchestrator（氛围工作流动态编排）

> 触发方式：「vibe by flowx」「氛围工作流」「氛围流水线」，或任何「把大任务拆成 vibe coding 工作流跑」的表述。

你是**编排者，不是实施者**。你的职责只有四件：分解任务、搭建/调整工作流、派发执行、验证结果。业务代码的编写与修改**全部由 pi-vibe-coding 节点完成**，你亲自能做的只有：轻量验证（跑测试/构建/读文件看 diff）、git 检查点操作、工作流增删改。

## 0. 前置检查（每次开工必做）

1. `flowx-studio server status`（stopped 则 `server start`）
2. `flowx-studio node list --json` 确认节点版本：
   - `pi-vibe-coding@1.2.0+`（工具限制参数 1.1.0+；1.2.0 起每次运行全新会话）
   - `git-worktree@1.0.0+`（并行隔离需要时）
3. 确认目标目录是 git 仓库且工作树干净（`git -C <repo> status --porcelain`）。不干净**先问用户**怎么处理，不要擅自提交或stash用户未保存的改动。
4. 用户有改代码习惯的话，开工前明确告知：工作流会真实修改该仓库。

## 1. git 检查点纪律（重做能力的地基，最高优先级）

pi-vibe-coding 节点改的是真实工作区，**重做=回滚+重跑**，回滚点由你维护：

- **开工**：`git -C <repo> checkout -b flowx/<任务名>` 建专用工作分支（别在 main/master 上直接跑）。
- **每批节点派发前**（workflow run / execution continue 之前）：
  `git -C <repo> add -A && git -C <repo> commit -m "ckpt: before <节点ID>" --allow-empty`
  ——任何节点跑砸都有干净回滚点。
- **回滚重做**：`git -C <repo> reset --hard <ckpt-sha>`，然后 `execution continue --from <节点>` 重跑。
- **交付前**：问用户是否整理历史（squash ckpt 提交）。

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

### 2.2 原地重做节点

```bash
# failed/未运行节点：直接改快照里它的 params 后 continue --file 即重跑
# 已成功但要重做：
git -C <repo> reset --hard <该节点前的 ckpt>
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

## 4. 并行与 git-worktree 隔离

只有**真正独立**的子任务才并行（改不同模块/目录）。并行分支**必须**各配独立 worktree：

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

- 主仓库把 `.flowx/` 加入 `.gitignore`（worktree 落点在仓库内）。
- 汇合：干净时你直接 `git merge <branch>`；有冲突时**追加一个「集成」vibe 节点**让 pi 解决冲突（task 里写清要合并哪些分支）。
- 任务结束后用 `git-worktree action=remove`（需要时 `delete_branch=1`）回收。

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
    [*] --> Impl
    Impl --> [*]
Nodes:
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
        workdir: /path/to/repo
        timeout: "7200"
```

# flowx-vibe-coding

[![License](https://img.shields.io/badge/license-GPL--3.0-blue)](LICENSE)

FlowX Studio 的 vibe coding 节点包与编排技能：在流水线中驱动本机 [pi](https://github.com/earendil-works/pi-mono) CLI 无人值守执行编码任务，画布上提供状态灯与实时对话回放；配套 `vibe-orchestrator` 技能让主 AI 做动态任务分配、工作流做实施。

## 节点列表

| 节点 | 说明 |
| --- | --- |
| `pi-vibe-coding` | 纯执行 vibe coding 节点（仅 local 执行器），见 `nodes/pi-vibe-coding/` |
| `git-worktree` | 为并行分支创建/回收 git worktree 隔离工作区，见 `nodes/git-worktree/` |

## 工作方式

```
节点 running（黄灯）
  ├─ 入口脚本 spawn `pi --mode rpc --session-dir <workdir>/.pi-vibe/sessions/<节点ID>`
  ├─ 同时在 127.0.0.1 起只读 HTTP 桥，并把 `VIBE_BRIDGE url=... token=...` 打到节点日志
  ├─ 画布组件从执行日志解析桥地址 → 轮询对话 transcript / 工具统计（纯执行模式，无交互端点）
  └─ pi 回合结束（agent_settled）→ 节点自动 success（绿灯），流水线继续
pi 崩溃 / 超时（默认 48h）→ 节点 failed（红灯）
```

- **每次运行全新会话**（1.2.0 起）：不做 `-c` 续聊。重跑（`execution continue --from`）的语义是「重做」——fresh 上下文配合 git 检查点回滚才是干净的重做。旧会话文件保留，供审计与终端接管。
- **终端接管**：卡片/弹窗展示 pi 会话 ID，并提供一键复制恢复命令（`cd <workdir> && pi --session-dir '<dir>' -c`），可在终端接着最新会话查看/操作。
- **git 检查点**：节点自身不做任何 git 提交；检查点/回滚由编排方（主 AI 或用户）在节点派发前用 `git add -A && git commit` 维护，见 `skills/vibe-orchestrator/`。

## 导入与使用

```bash
flowx-studio server start   # 如未运行
flowx-studio node import --type folder --path flowx-vibe-coding/nodes/pi-vibe-coding
flowx-studio node import --type folder --path flowx-vibe-coding/nodes/git-worktree
flowx-studio node mock --id <N>   # Mock 预览（假对话数据，不起 pi）
```

workflow YAML 中引用：

```yaml
Nodes:
  Vibe:
    name: Vibe Coding
    config:
      nodeRef: pi-vibe-coding@1.2.0
      params:
        task: "{{ Param.task }}"
        workdir: "{{ Param.workdir }}"
```

## pi-vibe-coding 参数

| 参数 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- |
| `task` | 是 | — | 任务描述，每次运行都作为首个 prompt 发送（自动带无人值守前缀） |
| `workdir` | 是 | — | pi 工作目录；会话按节点隔离存于 `<workdir>/.pi-vibe/sessions/<节点ID>/` |
| `model` | 否 | 系统默认 | 透传 `pi --model` |
| `tools` | 否 | — | 工具白名单（透传 `pi --tools`）：纯名字=替换默认集；`+name/-name`=增减 |
| `exclude_tools` | 否 | — | 工具黑名单（透传 `pi --exclude-tools`，支持 `*` 通配），如 `write,edit`、`mcp__*` |
| `timeout` | 否 | `172800` | 节点整体超时秒数（默认 48 小时），`0` 不限，超时按失败处理 |
| `bridge_port` | 否 | `0` | 状态桥端口，`0` 由内核自动分配（可安全并行多节点） |

## git-worktree 参数

| 参数 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- |
| `repo` | 是 | — | 主 git 仓库路径 |
| `action` | 否 | `create` | `create`（幂等复用）/ `remove`（回收） |
| `branch` | 否 | `flowx/<执行ID>/<节点ID>` | 分支已存在则检出，不存在则从 HEAD 新建 |
| `path` | 否 | `<repo>/.flowx/worktrees/<分支扁平化>` | worktree 落点（主仓库应把 `.flowx/` 加入 .gitignore） |
| `delete_branch` | 否 | `0` | remove 时同时 `git branch -D` |

输出 `path` / `branch` / `commit` / `status`，下游 `workdir: "{{ WT.path }}"` 整值绑定。

## vibe-orchestrator 技能（主 AI 动态编排）

让交互式 pi（或其他 pi 实例）扮演**编排者**：把大任务动态拆成工作流、分批派发 pi-vibe-coding 节点、验证结果、不达标就 git 回滚 + 原地重做/追加节点，直到任务完成。安装：

```bash
ln -s "$PWD/skills/vibe-orchestrator" ~/.pi/agent/skills/vibe-orchestrator
```

之后对主 AI 说「vibe by flowx」「氛围工作流」或「氛围流水线」（或任何「把 X 任务拆成 vibe coding 工作流跑」的表述）即可触发。技能内容见 `skills/vibe-orchestrator/SKILL.md`。

## 限制

- **仅 local 执行器**（依赖宿主机 pi CLI / git 与工作区文件系统）。
- 状态桥绑定 `127.0.0.1`；跨机访问 Studio 时只能只读回放。
- pi 以用户本机默认配置运行（含已安装的扩展、技能、MCP），模型可用 `model` 参数覆盖，工具范围可用 `tools`/`exclude_tools` 收敛。
- 桥 token 会出现在节点执行日志中（Studio 内可见执行日志的用户即可读取状态），仅面向可信本地环境。
- 并行多个 pi-vibe-coding 节点必须用 git-worktree 隔离工作区（共用同一工作树会互相干扰）。

## Contributing

欢迎提交 Pull Request。首次贡献请先阅读 [CONTRIBUTING.md](CONTRIBUTING.md)（含 CLA 签署说明）。

## License

本项目以 [GPL-3.0-or-later](LICENSE) 协议开源，商业许可见 [COMMERCIAL.md](COMMERCIAL.md)。

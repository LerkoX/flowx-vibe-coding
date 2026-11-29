const WIDGET_SPEC = {
  icon: '🌿',
  title: 'Git Worktree',
  fields: [
    { key: 'repo', label: '主仓库路径（repo）', kind: 'text', mono: true, placeholder: '/path/to/repo' },
    { key: 'action', label: '动作（action）', kind: 'select', options: ['create', 'remove'], default: 'create' },
    { key: 'branch', label: '分支名（留空自动 flowx/<执行>/<节点>）', kind: 'text', mono: true, placeholder: 'flowx/<exec>/<node>' },
    { key: 'path', label: '落点路径（留空自动 .flowx/worktrees/）', kind: 'text', mono: true, placeholder: '<repo>/.flowx/worktrees/<branch>' },
    { key: 'delete_branch', label: 'remove 时同时删除分支', kind: 'select', options: ['0', '1'], default: '0' },
  ],
  note: '为并行 vibe coding 分支提供独立工作区；下游节点 workdir 绑定本节点 path 输出',
}

const WIDGET_SPEC = {
  icon: '🔀',
  title: 'Git Merge',
  fields: [
    { key: 'repo', label: '主仓库路径（repo）', kind: 'text', mono: true, placeholder: '/path/to/repo' },
    { key: 'branch', label: '要合入的分支', kind: 'text', mono: true, placeholder: '{{ WT.branch }}' },
    { key: 'target_branch', label: '目标分支（留空 = 当前分支）', kind: 'text', mono: true, placeholder: 'main' },
    { key: 'squash', label: 'squash 压成单提交', kind: 'select', options: ['0', '1'], default: '0' },
    { key: 'message', label: '合并提交信息（留空自动生成）', kind: 'text', placeholder: 'merge: ...' },
    { key: 'remove_after', label: '合并后回收 worktree+分支', kind: 'select', options: ['0', '1'], default: '0' },
  ],
  note: '前置校验主仓库干净；冲突时自动 abort 并逐行输出冲突文件清单，编排器据此派集成节点解冲突后重跑',
}

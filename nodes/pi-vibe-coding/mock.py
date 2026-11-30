#!/usr/bin/env python3
"""pi-vibe-coding mock：不起 pi 与桥，产出与 1.4.0 emit_outputs 同构的输出块
供画布 UI 预览（outputs 无 transcript 键，带 transcript_file 假路径：
预览回放态的降级提示；tool_stats 仅计数汇总无逐次明细）。"""
import json
import os
import shlex
import time


def param(name, default=""):
    for key in ("VIBE_" + name.upper(), "FLOWX_PARAM_" + name.upper(), name.upper()):
        v = os.environ.get(key)
        if v:
            return v
    return default


workdir = os.path.abspath(os.path.expanduser(param("workdir", "~/vibe-workspace")))
task = param("task", "帮我重构登录模块")
now = int(time.time() * 1000)

# 假对话仅用于拼 summary/conclusion 文本（不再作为 transcript 输出：
# 1.4.0 起 outputs 无 transcript 键，回放态聊天流由降级提示接管）
convo = [
    {"i": 0, "role": "user", "text": task, "ts": now - 60_000},
    {"i": 1, "role": "assistant", "text": "好的，我先看一下登录模块的现有结构。",
     "ts": now - 55_000},
    # 工具条目保留结构真实感（回放态不再输出，仅拼结论文本用）
    {"i": 2, "role": "tool", "name": "bash", "args": '{"command":"ls src/auth"}',
     "text": "index.ts\nlogin.ts\nsession.ts", "durationMs": 1200, "ts": now - 54_000},
    {"i": 3, "role": "tool", "name": "grep", "args": '{"pattern":"refreshSession","path":"src/auth"}',
     "text": "src/auth/session.ts:12: export function refreshSession()", "durationMs": 850,
     "ts": now - 50_000},
    {"i": 4, "role": "tool", "name": "web_fetch", "args": '{"url":"https://example.com/docs"}',
     "text": "fetch failed: ETIMEDOUT after 30000ms", "isError": True, "durationMs": 30_100,
     "ts": now - 40_000},
    {"i": 5, "role": "assistant",
     "text": "已完成重构：\n- login.ts 拆分为 authenticate / authorize 两层\n- session.ts 增加过期刷新\n- 所有测试通过", "ts": now - 5_000},
]

tool_stats = {
    "total": 6,
    "skills": {"flowx-studio": 1},
    "mcp": {"chrome_navigate": 2},
    "builtin": {"bash": 1, "grep": 1, "web_fetch": 1},
}

fields = {
    "status": "success",
    "summary": convo[-1]["text"],
    "conclusion": convo[-1]["text"],
    "tool_stats": json.dumps(tool_stats, ensure_ascii=False),
    "session_id": "mock-01a08d53-3e7e-7ce3-b78a-590bcc18e240",
    "session_dir": os.path.join(workdir, ".pi-vibe", "sessions"),
    "workdir": workdir,
    "branch": "main",
    "model": "kimi-coding/k3-256k",
    "resume_command": f"cd {shlex.quote(workdir)} && pi --session-dir {shlex.quote(os.path.join(workdir, '.pi-vibe', 'sessions'))} -c",
    "turns": "2",
    "tool_calls": "3",
    "transcript_file": os.path.join(workdir, ".pi-vibe", "transcripts", "mock-01a08d53.json"),
    "dropped_messages": "0",
}

print("[pi-vibe-coding][mock] 模拟运行完成（未启动 pi）")
print("```flowx-yaml")
for k, v in fields.items():
    print(f"{k}: {json.dumps(str(v), ensure_ascii=False)}")
print("```")

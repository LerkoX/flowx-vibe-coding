#!/usr/bin/env python3
"""pi-vibe-coding 节点入口（仅 local 执行器，纯执行模式）。

驱动本机 pi CLI（--mode rpc）无人值守执行 vibe coding 任务，同时起一个
本地只读 HTTP 桥，向 FlowX Studio 画布组件暴露实时状态：

  - 节点 running（黄灯）期间，桥提供 /state 轮询（对话 transcript、
    工具调用统计、结论）；无任何交互端点（不能发消息/提问/完成/中止）；
  - pi 回合完全结束（agent_settled）→ 自动置成功（绿灯），流水线继续；
  - pi 崩溃 / 超时（默认 48h）→ 节点失败（红灯）；
  - 首个 prompt 自动加无人值守前缀（不要向用户提问，自主决策），
    且不注入 ask_user 扩展（pi 没有提问工具可用）；
  - 工具调用统计：tool_execution_end 事件逐条记录并分类——
    skill（read 调用且路径匹配 */skills/<名>/SKILL.md）、
    mcp（工具名不在内置集 read/write/edit/bash/grep/find/ls/web_search/web_fetch）、
    builtin（其余），经 /state.tool_stats 与节点输出 tool_stats 暴露；
  - pi 会话持久化在 <workdir>/.pi-vibe/，按 执行实例 × 节点 隔离：
    会话目录为 <workdir>/.pi-vibe/sessions/<节点ID>/；同一执行内同一节点
    重入（execution continue / 重跑）自动 -c 续聊并把 task 作为后续指令
    再次发送；全新执行一律开新会话。

桥接发现：启动后向 stdout 打印一行
  VIBE_BRIDGE url=http://127.0.0.1:<port> token=<token>
画布组件通过 Studio 执行日志 API 解析该行获得桥地址。

环境变量（flowx.json env 注入，VIBE_* 优先，兼容 FLOWX_PARAM_*/裸大写）：
  VIBE_TASK         任务描述（每次运行都作为 prompt 发送）
  VIBE_WORKDIR      pi 工作目录（会话状态存于 <workdir>/.pi-vibe/）
  VIBE_MODEL        可选，透传 --model
  VIBE_TOOLS        可选，透传 --tools（逗号分隔）。纯名字 = 白名单替换默认集
                    （默认 read/bash/edit/write，不给就没有了）；纯 +name/-name
                    形式 = 在默认集上增减；支持 * 通配
  VIBE_EXCLUDE_TOOLS 可选，透传 --exclude-tools（逗号分隔，支持 * 通配），
                    在其它选择结果之后禁用，MCP 工具可用 'mcp__*' 整体禁用
  VIBE_TIMEOUT      秒，0 表示不限，默认 172800（48 小时）
  VIBE_BRIDGE_PORT  桥接端口，0 表示由内核自动分配空闲端口（默认，避免并行节点端口冲突）

运行时注入（flowx 引擎自动提供，无需配置）：
  FLOWX_WORKFLOW_ID  执行实例标识（flowx-studio 中为 exec-<执行ID>），
                     与 FLOWX_NODE_ID 一起用于会话隔离
  FLOWX_NODE_ID      节点 ID（会话目录划分依据）
"""
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_MSG_CHARS = 5000    # 单条消息最大字符
MAX_MESSAGES = 1000     # 桥内最多保留条数（环形丢弃最旧）
MAX_TOOL_LOG = 500      # 工具调用日志最多保留条数
OUT_MSGS = 100          # 结束后写入 outputs.transcript 的最大条数
OUT_CHARS = 400_000     # outputs.transcript 最大字符

AUTO_FINISH_EVENT = threading.Event()   # agent_settled → 自动完成节点

# 无人值守前缀：纯执行模式没有用户可交互，明确告知 pi 自主决策
SOLO_PREFIX = (
    "【运行环境】你在自动化流水线节点中无人值守运行，没有任何用户可以交互："
    "请自主完成任务，全程不要向用户提问或请求确认，拿不准时按最合理的方案自行决定并继续；"
    "任务完成后直接给出结论总结。\n\n"
)

# 内置工具集：不在此列的工具名归为 MCP/扩展工具
BUILTIN_TOOLS = {
    "read", "write", "edit", "bash", "grep", "find", "ls",
    "web_search", "web_fetch", "context_tree_query",
}
# skill 判定：read 工具读取 */skills/<名>/SKILL.md
SKILL_RE = re.compile(r"/skills/([^/]+)/SKILL\.md")


def classify_tool(name, args_json):
    """工具调用分类：返回 (category, label)。

    category ∈ skill / mcp / builtin；label 为展示用名称
    （skill 取技能名，其余取工具名）。
    """
    if name == "read":
        try:
            path = (json.loads(args_json) or {}).get("path", "")
        except Exception:
            path = ""
        m = SKILL_RE.search(path or "")
        if m:
            return "skill", m.group(1)
        return "builtin", name
    if name in BUILTIN_TOOLS:
        return "builtin", name
    return "mcp", name


def param(name, default=""):
    for key in ("VIBE_" + name.upper(), "FLOWX_PARAM_" + name.upper(), name.upper()):
        v = os.environ.get(key)
        if v:
            return v
    return default


def log(msg):
    print(f"[pi-vibe-coding] {msg}", flush=True)


def log_error(msg):
    """写 error 级日志。行首 [flowx:error] 是 flowx 运行时的级别标记约定，
    会被剥离并按 error 级入库，前端据此给出失败提示。"""
    print(f"[flowx:error] [pi-vibe-coding] {msg}", flush=True)


def trunc(text, limit=MAX_MSG_CHARS):
    text = text or ""
    return text if len(text) <= limit else text[:limit] + f"…[截断，原 {len(text)} 字符]"


def git_branch(workdir):
    try:
        r = subprocess.run(
            ["git", "-C", workdir, "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        if r.returncode == 0:
            return r.stdout.strip()
        # 无提交的新仓库（unborn HEAD）
        r = subprocess.run(
            ["git", "-C", workdir, "symbolic-ref", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def text_of_content(content):
    """从 pi 消息 content 数组提取纯文本。"""
    if isinstance(content, str):
        return content
    parts = []
    for item in content or []:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(item.get("text", ""))
    return "\n".join(p for p in parts if p)


def tool_calls_of(content):
    """从 assistant 消息 content 数组提取工具调用摘要。"""
    calls = []
    for item in content or []:
        if isinstance(item, dict) and item.get("type") == "toolCall":
            calls.append({
                "name": item.get("name", "?"),
                "args": trunc(json.dumps(item.get("arguments"), ensure_ascii=False), 300),
            })
    return calls


class State:
    def __init__(self, workdir, task, model):
        # RLock：snapshot() 持锁后还会调 tool_stats()/conclusion()（内部再取锁），
        # 普通 Lock 会自锁死——处理线程永久攥锁，事件读取线程随之卡死（exec 2135 事故）
        self.lock = threading.RLock()
        self.workdir = workdir
        self.task = task
        self.model = model
        self.branch = git_branch(workdir)
        self.session_id = ""
        self.session_file = ""
        self.resumed = False
        self.messages = []      # [{i, role, text, name?, args?, isError?, tools?, ts}]
        self.dropped = 0
        self._next_i = 0
        self.busy = False
        self.finished = False   # agent_settled 自动完成
        self.error = None       # pi 崩溃/超时原因
        self.turns = 0
        self.tool_calls = 0
        self.tool_log = []      # [{name, args, isError, ts}] 逐次调用日志
        self._pending_tools = {}  # toolCallId -> {name, args}

    def add(self, role, text="", name="", args="", is_error=False, tools=None):
        with self.lock:
            entry = {
                "i": self._next_i,
                "role": role,
                "text": trunc(text),
                "ts": int(time.time() * 1000),
            }
            if name:
                entry["name"] = name
            if args:
                entry["args"] = trunc(args, 300)
            if is_error:
                entry["isError"] = True
            if tools:
                entry["tools"] = tools
            self._next_i += 1
            self.messages.append(entry)
            if len(self.messages) > MAX_MESSAGES:
                overflow = len(self.messages) - MAX_MESSAGES
                self.messages = self.messages[overflow:]
                self.dropped += overflow

    def add_tool_call(self, name, args, is_error):
        with self.lock:
            self.tool_log.append({
                "name": name,
                "args": trunc(args, 300),
                "isError": bool(is_error),
                "ts": int(time.time() * 1000),
            })
            if len(self.tool_log) > MAX_TOOL_LOG:
                self.tool_log = self.tool_log[-MAX_TOOL_LOG:]

    def tool_stats(self):
        """汇总工具调用：skills / mcp / builtin 三组（名称→次数），附最近调用列表。"""
        skills, mcp, builtin = {}, {}, {}
        with self.lock:
            log_entries = list(self.tool_log)
        for e in log_entries:
            cat, label = classify_tool(e["name"], e.get("args") or "")
            bucket = {"skill": skills, "mcp": mcp}.get(cat, builtin)
            bucket[label] = bucket.get(label, 0) + 1
        return {
            "total": len(log_entries),
            "skills": skills,
            "mcp": mcp,
            "builtin": builtin,
            "recent": log_entries[-20:],
        }

    def conclusion(self):
        with self.lock:
            return next(
                (m["text"] for m in reversed(self.messages) if m["role"] == "assistant" and m["text"]),
                "",
            )

    def snapshot(self, since):
        with self.lock:
            offset = max(0, since - self.dropped)
            msgs = self.messages[offset:]
            return {
                "busy": self.busy,
                "finished": self.finished,
                "error": self.error,
                "session_id": self.session_id,
                "session_file": self.session_file,
                "session_dir": os.path.dirname(self.session_file) if self.session_file else "",
                "workdir": self.workdir,
                "branch": self.branch,
                "task": self.task,
                "model": self.model,
                "resumed": self.resumed,
                "dropped": self.dropped,
                "total": self.dropped + len(self.messages),
                "turns": self.turns,
                "tool_calls": self.tool_calls,
                "tool_stats": self.tool_stats(),
                "conclusion": trunc(self.conclusion(), MAX_MSG_CHARS),
                "messages": msgs,
                "resume_command": resume_command(self.session_file, self.workdir),
            }


def resume_command(session_file, workdir=""):
    if not session_file:
        return ""
    # pi -c（findMostRecentSession）按会话 header 的 cwd 匹配「当前终端目录」，
    # 不在 workdir 下执行会匹配不到任何会话而开新空会话（历史为空），
    # 因此命令必须先 cd 进 workdir。
    cmd = f"pi --session-dir {shlex.quote(os.path.dirname(session_file))} -c"
    if workdir:
        cmd = f"cd {shlex.quote(workdir)} && {cmd}"
    return cmd


class PiRpc:
    """pi --mode rpc 子进程封装。"""

    def __init__(self, workdir, sessions_dir, model, resumed, on_event, extra_args=None, extra_env=None):
        args = ["pi", "--mode", "rpc", "--session-dir", sessions_dir]
        if resumed:
            args.append("-c")
        if model:
            args += ["--model", model]
        args += list(extra_args or [])
        env = dict(os.environ)
        env.update(extra_env or {})
        log(f"启动 pi: {' '.join(args)} (cwd={workdir})")
        self.proc = subprocess.Popen(
            args,
            cwd=workdir,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self._send_lock = threading.Lock()
        self._reader = threading.Thread(target=self._read_loop, args=(on_event,), daemon=True)
        self._reader.start()

    def send(self, obj):
        line = json.dumps(obj, ensure_ascii=False)
        with self._send_lock:
            try:
                self.proc.stdin.write(line + "\n")
                self.proc.stdin.flush()
                return True
            except (BrokenPipeError, ValueError) as e:
                log(f"写入 pi stdin 失败: {e}")
                return False

    def terminate(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass

    def poll(self):
        return self.proc.poll()

    def _read_loop(self, on_event):
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            try:
                on_event(ev)
            except Exception as e:
                log(f"事件处理异常: {e}")


class BridgeHandler(BaseHTTPRequestHandler):
    """只读状态桥：仅 GET /state 与 /health，无任何交互端点。"""

    state = None       # State
    token = ""

    def log_message(self, *a):
        pass

    # --- 工具 ---
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Vibe-Token")

    def _auth_ok(self):
        if self.headers.get("X-Vibe-Token") == self.token:
            return True
        # 兼容 ?token= 查询参数
        from urllib.parse import urlparse, parse_qs
        q = parse_qs(urlparse(self.path).query)
        return q.get("token", [None])[0] == self.token

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    # --- 路由 ---
    def do_GET(self):
        if not self._auth_ok():
            return self._json(401, {"error": "unauthorized"})
        from urllib.parse import urlparse, parse_qs
        u = urlparse(self.path)
        if u.path == "/state":
            since = int(parse_qs(u.query).get("since", ["0"])[0] or 0)
            return self._json(200, self.state.snapshot(since))
        if u.path == "/health":
            return self._json(200, {"ok": True})
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        # 纯执行模式：无任何交互端点
        return self._json(410, {"error": "纯执行模式：桥不提供交互端点"})


def maybe_auto_finish(state):
    """agent_settled 后调用：无条件自动完成节点（纯执行模式）。"""
    if state.finished or state.error:
        return
    log("pi 回合结束，自动完成节点")
    state.finished = True
    AUTO_FINISH_EVENT.set()


def handle_event(state, ev):
    """处理 pi rpc 事件流，维护对话 transcript 与忙闲状态。"""
    t = ev.get("type")

    if t == "response":
        cmd = ev.get("command")
        data = ev.get("data") or {}
        if cmd == "get_state" and ev.get("success"):
            with state.lock:
                state.session_id = data.get("sessionId", "")
                state.session_file = data.get("sessionFile", "")
            log(f"pi 会话: {state.session_id}")
        elif cmd == "get_messages" and ev.get("success"):
            rebuild_history(state, data.get("messages") or [])
        elif cmd == "prompt" and not ev.get("success"):
            state.add("system", f"prompt 被拒绝: {ev.get('error') or ev}")
        return

    if t == "turn_start":
        with state.lock:
            state.busy = True
    elif t == "agent_end":
        with state.lock:
            state.busy = False
    elif t == "agent_settled":
        with state.lock:
            state.busy = False
        maybe_auto_finish(state)
    elif t == "turn_end":
        with state.lock:
            state.turns += 1
            state.busy = False
    elif t == "tool_execution_start":
        with state.lock:
            state._pending_tools[ev.get("toolCallId", "")] = {
                "name": ev.get("toolName", "?"),
                "args": trunc(json.dumps(ev.get("args"), ensure_ascii=False), 300),
            }
    elif t == "tool_execution_end":
        pending = None
        with state.lock:
            state.tool_calls += 1
            pending = state._pending_tools.pop(ev.get("toolCallId", ""), {})
        name = pending.get("name", ev.get("toolName", "?"))
        args = pending.get("args", "")
        is_error = bool(ev.get("isError"))
        state.add_tool_call(name, args, is_error)
        result = ev.get("result")
        preview = trunc(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str), 500)
        state.add("tool", preview, name=name, args=args, is_error=is_error)
    elif t == "message_end":
        msg = ev.get("message") or {}
        role = msg.get("role")
        content = msg.get("content")
        if role == "user":
            text = text_of_content(content)
            with state.lock:
                # 去重：入口对用户消息做了乐观追加，pi 的 message_end 会再回显一次
                if state.messages and state.messages[-1]["role"] == "user" and state.messages[-1]["text"] == trunc(text):
                    return
            state.add("user", text)
        elif role == "assistant":
            state.add("assistant", text_of_content(content), tools=tool_calls_of(content))


def rebuild_history(state, messages):
    """续聊重入：从 get_messages 结果重建对话记录。"""
    count = 0
    for msg in messages:
        role = msg.get("role")
        content = msg.get("content")
        if role == "user":
            state.add("user", text_of_content(content))
            count += 1
        elif role == "assistant":
            state.add("assistant", text_of_content(content), tools=tool_calls_of(content))
            count += 1
        elif role == "toolResult":
            preview = trunc(json.dumps(msg.get("content"), ensure_ascii=False, default=str), 500)
            state.add("tool", preview, name=msg.get("toolName", "?"),
                      is_error=bool(msg.get("isError")))
            count += 1
    log(f"已从历史会话重建 {count} 条消息")


def emit_outputs(state, status):
    """打印 flowx-yaml 输出块。"""
    with state.lock:
        msgs = list(state.messages[-OUT_MSGS:])
        turns, tool_calls = state.turns, state.tool_calls
        dropped = state.dropped
    conclusion = state.conclusion()
    transcript = json.dumps(msgs, ensure_ascii=False)
    while len(transcript) > OUT_CHARS and msgs:
        msgs = msgs[len(msgs) // 2:]
        transcript = json.dumps(msgs, ensure_ascii=False)

    fields = {
        "status": status,
        "summary": trunc(conclusion, 2000),
        "conclusion": trunc(conclusion, MAX_MSG_CHARS),
        "tool_stats": json.dumps(state.tool_stats(), ensure_ascii=False),
        "session_id": state.session_id,
        "session_dir": os.path.dirname(state.session_file) if state.session_file else "",
        "workdir": state.workdir,
        "branch": git_branch(state.workdir),
        "resume_command": resume_command(state.session_file, state.workdir),
        "turns": str(turns),
        "tool_calls": str(tool_calls),
        "transcript": transcript,
        "dropped_messages": str(dropped),
    }
    print("```flowx-yaml")
    for k, v in fields.items():
        print(f"{k}: {json.dumps(str(v), ensure_ascii=False)}")
    print("```")
    sys.stdout.flush()


def main():
    task = param("task")
    workdir = os.path.abspath(os.path.expanduser(param("workdir")))
    model = param("model")
    timeout = int(param("timeout", "172800") or "172800")  # 默认 48 小时
    bridge_port = int(param("bridge_port", "0") or 0)
    tools = param("tools").strip()
    exclude_tools = param("exclude_tools").strip()

    # 工具限制：透传 pi CLI 的 --tools / --exclude-tools（docs/cli.md Tools 节）。
    extra_pi_args = []
    if tools:
        extra_pi_args += ["--tools", tools]
    if exclude_tools:
        extra_pi_args += ["--exclude-tools", exclude_tools]

    if not task:
        log_error("错误: task 参数为空")
        sys.exit(1)
    if not shutil.which("pi"):
        log_error("错误: 未找到 pi CLI（不在 PATH 中）")
        sys.exit(1)
    os.makedirs(workdir, exist_ok=True)

    vibe_dir = os.path.join(workdir, ".pi-vibe")

    # 会话按 执行实例 × 节点 隔离：同一 workdir 允许被流水线中多个本节点复用，
    # 每个节点有独立的会话子目录与 execution-id 标记；pi -c 只在本节点目录内
    # 挑最新会话。无 FLOWX_NODE_ID（旧版运行时 / mock）时回退共享 sessions 根目录。
    node_id = re.sub(r"[^A-Za-z0-9_-]", "_", os.environ.get("FLOWX_NODE_ID", ""))
    if node_id:
        sessions_dir = os.path.join(vibe_dir, "sessions", node_id)
        marker_path = os.path.join(vibe_dir, f"execution-id.{node_id}")
    else:
        sessions_dir = os.path.join(vibe_dir, "sessions")
        marker_path = os.path.join(vibe_dir, "execution-id")
    os.makedirs(sessions_dir, exist_ok=True)

    state = State(workdir, task, model)

    # 同一执行内同一节点的续跑/重入（执行 ID 相同）才 -c 续聊；
    # 全新执行或同 workdir 的其他节点，开新会话（旧会话文件保留，仅不再自动接入）。
    has_sessions = any(f.endswith(".jsonl") for f in os.listdir(sessions_dir))
    exec_id = os.environ.get("FLOWX_WORKFLOW_ID", "")
    prev_exec_id = ""
    try:
        with open(marker_path, encoding="utf-8") as f:
            prev_exec_id = f.read().strip()
    except OSError:
        pass
    if exec_id:
        state.resumed = has_sessions and prev_exec_id == exec_id
        try:
            with open(marker_path, "w", encoding="utf-8") as f:
                f.write(exec_id)
        except OSError as e:
            log(f"警告: 写入 execution-id 标记失败: {e}")
    else:
        # 无执行标识（旧版运行时 / mock），回退旧行为：有会话即续聊
        state.resumed = has_sessions
    log(f"工作区: {workdir} 分支: {state.branch or '(非 git 仓库)'} 续聊: {state.resumed}（纯执行模式）")
    if extra_pi_args:
        log(f"工具限制: {' '.join(extra_pi_args)}")

    # --- 启动只读 HTTP 桥 ---
    token = secrets.token_hex(8)
    BridgeHandler.state = state
    BridgeHandler.token = token
    # bridge_port=0（默认）由内核直接分配空闲端口——不要用「先探测再绑定」的两步式
    # 选口：并行节点会同时探到同一空闲端口，绑定方必有一边 EADDRINUSE（exec 149 事故）。
    server = ThreadingHTTPServer(("127.0.0.1", bridge_port), BridgeHandler)
    port = server.server_address[1]
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # 发现行：画布组件从执行日志解析
    bridge_url = f"http://127.0.0.1:{port}"
    print(f"VIBE_BRIDGE url={bridge_url} token={token}", flush=True)
    log(f"状态桥已就绪: {bridge_url}")

    # --- 启动 pi rpc ---
    pi = PiRpc(
        workdir, sessions_dir, model, state.resumed,
        lambda ev: handle_event(state, ev),
        extra_args=extra_pi_args,
    )

    def on_signal(signum, frame):
        pi.terminate()
        sys.exit(1)
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)

    # --- 初始化会话并下发任务 ---
    # 纯执行模式：task 每次运行都作为 prompt 发送——全新会话带无人值守前缀；
    # 续聊重入时作为后续指令追加（上下文里已有历史，不再加前缀）。
    time.sleep(1)  # 等 pi rpc 启动
    pi.send({"type": "get_state"})
    if state.resumed:
        pi.send({"type": "get_messages"})
        state.add("user", task)
        with state.lock:
            state.busy = True
        pi.send({"type": "prompt", "message": task})
    else:
        first = SOLO_PREFIX + task
        state.add("user", first)
        with state.lock:
            state.busy = True
        pi.send({"type": "prompt", "message": first})

    # --- 主等待循环 ---
    start = time.time()
    status = None
    while True:
        if AUTO_FINISH_EVENT.is_set():
            status = "success"
            break
        rc = pi.poll()
        if rc is not None:
            state.error = f"pi 进程退出 (exit={rc})"
            status = "error"
            break
        if timeout > 0 and time.time() - start > timeout:
            state.error = f"超时 ({timeout}s)"
            status = "timeout"
            break
        time.sleep(0.5)

    # --- 收尾 ---
    if status == "success":
        pi.send({"type": "abort"})  # 停掉进行中的流
        time.sleep(1)
    pi.terminate()
    if state.error:
        log_error(f"结束: {status} ({state.error})")
    else:
        log(f"结束: {status}，会话可用 {resume_command(state.session_file, state.workdir)} 恢复")
    emit_outputs(state, status)
    server.shutdown()
    sys.exit(0 if status == "success" else 1)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log_error(f"节点异常: {e}")
        log(traceback.format_exc())
        sys.exit(1)

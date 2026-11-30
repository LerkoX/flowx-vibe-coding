#!/usr/bin/env python3
"""pi-vibe-coding 节点入口（仅 local 执行器，纯执行模式）。

驱动本机 pi CLI（--mode rpc）无人值守执行 vibe coding 任务，同时起一个
本地只读 HTTP 桥，向 FlowX Studio 画布组件暴露实时状态：

  - 节点 running（黄灯）期间，桥提供 /state 轮询（对话 transcript、
    工具调用统计、结论）；无任何交互端点（不能发消息/提问/完成/中止）；
  - pi 回合完全结束（agent_settled）→ 自动置成功（绿灯），流水线继续；
    回合中出现错误助手消息（stopReason=error / errorMessage，如 429 配额耗尽）
    → 节点判失败（红灯），错误摘要写入 conclusion 与日志（同类去重汇总，不吞掉）；
  - pi 崩溃 / 超时（默认 48h）→ 节点失败（红灯）；
  - 首个 prompt 自动加无人值守前缀（不要向用户提问，自主决策），
    且不注入 ask_user 扩展（pi 没有提问工具可用）；
  - 工具调用统计：tool_execution_end 事件逐条记录并分类——
    skill（read 调用且路径匹配 */skills/<名>/SKILL.md）、
    mcp（工具名不在内置集 read/write/edit/bash/grep/find/ls/web_search/web_fetch）、
    builtin（其余），经 /state.tool_stats 与节点输出 tool_stats 暴露；
  - 实际模型上报：get_state 响应 data.model（provider/id/name，权威来源）+
    assistant 消息 provider/model 兜底 → /state.model_actual / model_name
    与节点输出 model；参数留空时即 pi 解析出的默认模型；
  - 对话记录不进节点输出（引擎把每个 output 打一行进 execution logs，
    40 万字符级 transcript 会撑爆日志工具）：压缩 JSON 落盘（1.6.0 起落在
    workdir 之外，避免 worktree 回收带走记录）：
      VIBE_TRANSCRIPT_DIR（若给）/ 默认 ~/flowx-output/vibe-transcripts/ /
      兜底 <workdir>/.pi-vibe/transcripts/（前两者不可写时）
    文件名 <执行ID>-<节点ID>.json（同执行多节点不互相覆盖）；
    outputs 只带 transcript_file 路径；tool_stats 只留计数汇总，无逐次明细；
  - pi 会话按节点隔离持久化在 <workdir>/.pi-vibe/sessions/<节点ID>/，
    **每次运行一律开新会话，不做 -c 续聊**——纯执行模式没有聊天 UI，
    重跑（execution continue --from）的语义是「重做」而非「继续聊」，
    fresh 上下文配合 git 检查点回滚才是干净的重做；
    旧会话文件保留，outputs.resume_command 可用于终端手动接管最新会话。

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
  VIBE_TRANSCRIPT_DIR 可选，transcript 落盘目录（绝对路径）；不给则用
                     ~/flowx-output/vibe-transcripts/，不可写再兜底 workdir 内

运行时注入（flowx 引擎自动提供，无需配置）：
  FLOWX_WORKFLOW_ID  执行实例标识（flowx-studio 中为 exec-<执行ID>），
                     与 FLOWX_NODE_ID 一起用于会话隔离与 transcript 文件名
  FLOWX_NODE_ID      节点 ID（会话目录划分依据 + transcript 文件名后缀）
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
OUT_MSGS = 100          # 结束后落盘 transcript 文件的最大条数
OUT_CHARS = 800_000     # transcript 文件最大字符（1.4.0 起写文件不进 outputs，
                        # 引擎不再把它整行打进执行日志）。预算核算：工具条目放宽到
                        # args≤1200 + text≤4000 后，100 条 + JSON 转义膨胀可达
                        # ~700K，超限由减半丢弃循环兜底
# transcript 默认落盘目录（1.6.0）：workdir 是 git worktree，收尾 git-merge
# remove_after=1 会删掉 worktree，落盘在 workdir 内的记录会随之消失（exec 2151
# 实证：回放永久看不到）。~/flowx-output 在 Studio 媒体白名单内 → 回放可直接读。
DEFAULT_TRANSCRIPT_DIR = "~/flowx-output/vibe-transcripts"

MAX_TOOL_ARGS = 1200    # 工具入参截断上限（画布工具弹窗展示完整入参）
MAX_TOOL_TEXT = 4000    # 工具输出预览截断上限（画布工具弹窗展示完整输出）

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
                "args": trunc(json.dumps(item.get("arguments"), ensure_ascii=False), MAX_TOOL_ARGS),
            })
    return calls


def tool_result_text(result):
    """tool_execution_end 的 result（{content:[{type,text}],details}）提取可读文本。

    直接 json.dumps 会把 content 结构噪声算进截断预算，弹窗/预览可读性差；
    无文本块时回退整体 JSON dump（保留 details 供排查）。"""
    if isinstance(result, str):
        return result
    if isinstance(result, dict):
        content = result.get("content")
        if isinstance(content, list):
            parts = [c.get("text", "") for c in content
                     if isinstance(c, dict) and c.get("type") == "text" and c.get("text")]
            if parts:
                return "\n".join(parts)
    return json.dumps(result, ensure_ascii=False, default=str)


def pi_error_of(msg):
    """pi 错误回合判定（stopReason=error 或 errorMessage 非空，如 429 配额耗尽）。

    返回错误摘要文本；正常消息返回空串。"""
    if msg.get("stopReason") != "error" and not msg.get("errorMessage"):
        return ""
    err = msg.get("errorMessage") or text_of_content(msg.get("content")) or "stopReason=error"
    return trunc(str(err), 500)


class State:
    def __init__(self, workdir, task, model):
        # RLock：snapshot() 持锁后还会调 tool_stats()/conclusion()（内部再取锁），
        # 普通 Lock 会自锁死——处理线程永久攥锁，事件读取线程随之卡死（exec 2135 事故）
        self.lock = threading.RLock()
        self.workdir = workdir
        self.task = task
        self.model = model          # 参数原值（向后兼容保留；留空 = pi 默认）
        self.model_actual = ""      # 实际模型 provider/id（get_state/message_end 上报）
        self.model_name = ""        # 实际模型显示名（如 "Kimi K3-256K"，仅 get_state 提供）
        self.branch = git_branch(workdir)
        self.session_id = ""
        self.session_file = ""
        self.resumed = False
        self.pi_errors = {}      # 错误摘要 -> 次数：pi 错误回合去重累计（多轮 429 只报一次汇总）
        self.messages = []      # [{i, role, text, name?, args?, isError?, tools?, ts}]
        self.dropped = 0
        self._next_i = 0
        self.busy = False
        self.finished = False   # agent_settled 自动完成
        self.error = None       # pi 崩溃/超时原因（终止性错误）
        self.warnings = []      # 瞬时错误已恢复的警告（success 时追加，不判失败）
        self.last_error_i = -1  # 最近一次 pi 错误回合的 transcript 序号
        self.last_success_i = -1  # 最近一次成功助手回复（非空 text/tools）的序号
        self.turns = 0
        self.tool_calls = 0
        self.tool_log = []      # [{name, args, isError, ts}] 逐次调用日志
        self._pending_tools = {}  # toolCallId -> {name, args}

    def add(self, role, text="", name="", args="", is_error=False, tools=None, duration=None):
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
                entry["args"] = trunc(args, MAX_TOOL_ARGS)
            if is_error:
                entry["isError"] = True
            if tools:
                entry["tools"] = tools
            if duration is not None:
                # tool_execution_end 事件自带的执行耗时（单调钟）；旧回放数据无此字段
                entry["durationMs"] = int(duration)
            self._next_i += 1
            self.messages.append(entry)
            if len(self.messages) > MAX_MESSAGES:
                overflow = len(self.messages) - MAX_MESSAGES
                self.messages = self.messages[overflow:]
                self.dropped += overflow
            return entry["i"]

    def add_tool_call(self, name, args, is_error):
        with self.lock:
            self.tool_log.append({
                "name": name,
                "args": trunc(args, MAX_TOOL_ARGS),
                "isError": bool(is_error),
                "ts": int(time.time() * 1000),
            })
            if len(self.tool_log) > MAX_TOOL_LOG:
                self.tool_log = self.tool_log[-MAX_TOOL_LOG:]

    def note_pi_error(self, err):
        """记录 pi 回合错误；同类错误合并计数（汇总去重，避免多轮 429 重复报）。"""
        with self.lock:
            self.pi_errors[err] = self.pi_errors.get(err, 0) + 1

    def pi_error_summary(self):
        with self.lock:
            return "; ".join(
                (f"{msg} ×{n}" if n > 1 else msg) for msg, n in self.pi_errors.items()
            )

    def pi_error_total(self):
        with self.lock:
            return sum(self.pi_errors.values())

    def mark_error(self, i):
        """记录最近一次 pi 错误回合的 transcript 序号（序号单调递增，取 max 兜底）。"""
        with self.lock:
            if i > self.last_error_i:
                self.last_error_i = i

    def mark_success(self, i):
        """记录最近一次成功助手回复（非空 text 或 tools）的 transcript 序号。"""
        with self.lock:
            if i > self.last_success_i:
                self.last_success_i = i

    def has_terminal_error(self):
        """终止性错误：最后一个错误在最后一个成功回复之后（或从未有成功回复）。

        429 配额耗尽/上下文超限等场景 pi 放弃后 settle，错误是回合末尾状态 → 失败；
        瞬时网络错误（如 Connection error）后 pi 自动重试又产出成功回复 → 非终止。"""
        with self.lock:
            return self.last_error_i >= 0 and self.last_error_i > self.last_success_i

    def transient_warning(self):
        """瞬时错误已恢复的警告文案：去重消息拼接，总次数放前缀。"""
        with self.lock:
            total = sum(self.pi_errors.values())
            msgs = list(self.pi_errors.keys())
        body = "; ".join(msgs)
        return f"⚠️ 运行中曾出现 {total} 次瞬时错误（已自动重试成功）：{body}"

    def tool_stats(self):
        """汇总工具调用：skills / mcp / builtin 三组（名称→次数），仅计数汇总。

        不含逐次调用明细（recent）——明细就是 AI 执行过程且体积大，会跟着
        outputs 进执行日志（方案 A 日志精简）；桥 /state 与节点输出共用本结构。"""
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
                "warnings": list(self.warnings),
                "session_id": self.session_id,
                "session_file": self.session_file,
                "session_dir": os.path.dirname(self.session_file) if self.session_file else "",
                "workdir": self.workdir,
                "branch": self.branch,
                "task": self.task,
                "model": self.model,
                "model_actual": self.model_actual,
                "model_name": self.model_name,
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
    """agent_settled 后调用：pi 回合错误分级判定。

    - 终止性错误（错误后无任何成功助手回复，如 429 配额耗尽、上下文超限）→ 失败；
    - 瞬时错误已恢复（错误后又出现成功回复）→ 成功 + 警告（不判失败）。
    """
    if state.finished or state.error:
        return
    if state.has_terminal_error():
        summary = state.pi_error_summary()
        state.error = f"pi 回合失败: {summary}"
        log_error(state.error)
    else:
        state.finished = True
        if state.pi_errors:
            warn = state.transient_warning()
            state.warnings.append(warn)
            log(warn)
        log("pi 回合结束，自动完成节点")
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
                # data.model 是完整 Model 对象（provider/id/name）：pi 本次启动实际
                # 解析出的模型（含 --model 透传与各级配置默认的最终效果），
                # 比自行复刻解析优先级可靠；无选择模型时字段缺省
                m = data.get("model")
                if isinstance(m, dict) and m.get("id"):
                    state.model_actual = f"{m.get('provider', '')}/{m['id']}".lstrip("/")
                    state.model_name = str(m.get("name", "") or "")
            log(f"pi 会话: {state.session_id}"
                + (f" 模型: {state.model_actual}" if state.model_actual else ""))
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
                "args": trunc(json.dumps(ev.get("args"), ensure_ascii=False), MAX_TOOL_ARGS),
            }
    elif t == "tool_execution_end":
        pending = None
        with state.lock:
            state.tool_calls += 1
            pending = state._pending_tools.pop(ev.get("toolCallId", ""), {})
        name = pending.get("name", ev.get("toolName", "?"))
        args = pending.get("args", "")
        is_error = bool(ev.get("isError"))
        # 事件自带 durationMs（单调钟计时的工具执行耗时；工具未真正执行时缺省）
        duration = ev.get("durationMs")
        state.add_tool_call(name, args, is_error)
        state.add("tool", trunc(tool_result_text(ev.get("result")), MAX_TOOL_TEXT),
                  name=name, args=args, is_error=is_error, duration=duration)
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
            # 实际模型兑底：get_state 未上报 model 时，assistant 消息自带的
            # provider/model 仍可回填；运行中切换模型也经此刷新
            prov, mid = msg.get("provider") or "", msg.get("model") or ""
            if prov and mid:
                with state.lock:
                    state.model_actual = f"{prov}/{mid}"
            # pi 错误回合（如 429 配额耗尽）先累计去重；收尾时按「错误后是否有
            # 成功回复」分级：终止性→失败，已恢复→成功+警告（见 maybe_auto_finish）
            err = pi_error_of(msg)
            text = text_of_content(content)
            tools = tool_calls_of(content)
            if err:
                state.note_pi_error(err)
                log_error(f"pi 回合错误: {err}")
            i = state.add("assistant", text, tools=tools)
            if err:
                state.mark_error(i)
            elif text.strip() or tools:
                state.mark_success(i)


def safe_name(raw, fallback="run"):
    """文件名安全化：非 [A-Za-z0-9_.-] 字符替换 `_`，截 120 字符。"""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(raw or ""))[:120] or fallback


def _writable_dir(path):
    """确保目录存在且可写（写探针文件验证；探针失败抛异常，由调用方兜底）。"""
    os.makedirs(path, exist_ok=True)
    probe = os.path.join(path, f".vibe_probe_{os.getpid()}")
    with open(probe, "w", encoding="utf-8") as f:
        f.write("ok")
    try:
        os.unlink(probe)
    except OSError:
        pass


def transcript_dir(state):
    """transcript 落盘目录（1.6.0：优先 workdir 之外的稳定目录）。

    优先级：VIBE_TRANSCRIPT_DIR（显式指定则只用它，不可写即兜底——不静默改投默认
    目录，以免掩盖配置错误；相对路径按 CWD 解析）
          → 默认 ~/flowx-output/vibe-transcripts/（Studio 媒体白名单内，回放可直读）
          → 兜底 <workdir>/.pi-vibe/transcripts/（上级目录不可写时，warn 后仍保证不失败）。"""
    env_dir = os.environ.get("VIBE_TRANSCRIPT_DIR", "").strip()
    candidates = []
    if env_dir:
        candidates.append(("VIBE_TRANSCRIPT_DIR", os.path.abspath(os.path.expanduser(env_dir))))
    else:
        candidates.append(("默认", os.path.abspath(os.path.expanduser(DEFAULT_TRANSCRIPT_DIR))))
    for label, path in candidates:
        try:
            _writable_dir(path)
            return path
        except Exception as e:
            log(f"⚠️ transcript 目录不可用（{label}: {path}）: {e}")
    fallback = os.path.join(state.workdir, ".pi-vibe", "transcripts")
    log(f"⚠️ transcript 回退到 workdir 内目录（worktree 回收会一并删除，回放可能失效）: {fallback}")
    return fallback


def transcript_file_name(state):
    """transcript 文件名：<执行ID>-<节点ID>.json。

    执行 ID 取 FLOWX_WORKFLOW_ID（flowx-studio 中为 exec-<ID>），手动运行回退 pi
    会话 ID / 时间戳；节点 ID 取 FLOWX_NODE_ID（1.6.0 起必带——同一执行会有多个
    本节点并行（exec 2151 有 6 个），只用执行 ID 会互相覆盖）。nodeId 缺失时退回
    <执行ID>.json 并 warn。"""
    exec_id = safe_name(os.environ.get("FLOWX_WORKFLOW_ID", "")
                        or state.session_id
                        or f"run-{int(time.time())}")
    node_id = os.environ.get("FLOWX_NODE_ID", "").strip()
    if not node_id:
        log("⚠️ 无 FLOWX_NODE_ID，transcript 文件名退回 <执行ID>.json（同执行多节点会互相覆盖）")
        return f"{exec_id}.json"
    return f"{exec_id}-{safe_name(node_id, 'node')}.json"


def transcript_file_path(state):
    """transcript 落盘完整路径 = transcript_dir(state) / transcript_file_name(state)。"""
    return os.path.join(transcript_dir(state), transcript_file_name(state))


def write_transcript_file(state, transcript, count=None):
    """方案 A（日志精简）：完整对话记录写文件而非进 outputs——引擎会把每个
    output 打一行进 execution logs，40 万字符级 transcript 实测撑爆日志工具。
    写盘失败只置空串并打 warn，绝不能让节点因此失败。"""
    if count is None:
        try:
            count = len(json.loads(transcript))
        except Exception:
            count = -1
    try:
        path = transcript_file_path(state)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(transcript)
        log(f"transcript 落盘: {path}（{count} 条 / {len(transcript)} 字符）")
        return path
    except Exception as e:
        log(f"⚠️ transcript 落盘失败（不影响节点结果）: {e}")
        return ""


def emit_outputs(state, status):
    """打印 flowx-yaml 输出块。"""
    with state.lock:
        msgs = list(state.messages[-OUT_MSGS:])
        turns, tool_calls = state.turns, state.tool_calls
        dropped = state.dropped
        model_actual = state.model_actual
    conclusion = state.conclusion()
    # 终止性 pi 错误回合摘要必须出现在 conclusion（流水线靠它看到失败原因，不得吞掉）；
    # 瞬时错误已恢复不在此列（success 时改为追加警告，见下）。
    err_summary = state.pi_error_summary()
    if err_summary and status != "success":
        conclusion = (f"pi 回合失败: {err_summary}\n\n{conclusion}" if conclusion
                      else f"pi 回合失败: {err_summary}")
    if status == "success" and state.warnings:
        warning = "\n".join(state.warnings)
        conclusion = f"{conclusion}\n\n{warning}" if conclusion else warning
    transcript = json.dumps(msgs, ensure_ascii=False)
    while len(transcript) > OUT_CHARS and msgs:
        msgs = msgs[len(msgs) // 2:]
        transcript = json.dumps(msgs, ensure_ascii=False)
    # 方案 A：同样的压缩 JSON 落盘到 workdir 之外的稳定目录（1.6.0），
    # outputs 只带文件路径，执行日志不再出现 transcript 巨行
    transcript_file = write_transcript_file(state, transcript, count=len(msgs))

    fields = {
        "status": status,
        "summary": trunc(conclusion, 2000),
        "conclusion": trunc(conclusion, MAX_MSG_CHARS),
        "tool_stats": json.dumps(state.tool_stats(), ensure_ascii=False),
        "session_id": state.session_id,
        "session_dir": os.path.dirname(state.session_file) if state.session_file else "",
        "workdir": state.workdir,
        "branch": git_branch(state.workdir),
        "model": model_actual,
        "resume_command": resume_command(state.session_file, state.workdir),
        "turns": str(turns),
        "tool_calls": str(tool_calls),
        "transcript_file": transcript_file,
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

    # 会话按节点隔离（同一 workdir 允许被流水线中多个本节点复用）。
    # 每次运行一律开新会话（1.2.0 起移除 -c 续聊：重跑=重做）；
    # 旧会话文件保留在目录中，供终端 resume_command 手动接管最新会话。
    node_id = re.sub(r"[^A-Za-z0-9_-]", "_", os.environ.get("FLOWX_NODE_ID", ""))
    sessions_dir = (os.path.join(vibe_dir, "sessions", node_id)
                    if node_id else os.path.join(vibe_dir, "sessions"))
    os.makedirs(sessions_dir, exist_ok=True)

    state = State(workdir, task, model)
    log(f"工作区: {workdir} 分支: {state.branch or '(非 git 仓库)'} 会话: 全新（不支持续聊，重跑=重做）")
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
    # 纯执行模式：每次运行都开新会话，task 带无人值守前缀作为首个 prompt。
    time.sleep(1)  # 等 pi rpc 启动
    pi.send({"type": "get_state"})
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
            # agent_settled：无错误回合 → success；有 pi 错误（如 429）→ error
            status = "error" if state.error else "success"
            break
        rc = pi.poll()
        if rc is not None:
            # 不覆盖已记录的 pi 回合失败（错误回合后进程又崩溃时两条信息都在 conclusion）
            if not state.error:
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

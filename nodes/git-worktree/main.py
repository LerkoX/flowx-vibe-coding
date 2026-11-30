#!/usr/bin/env python3
"""git-worktree 节点：为 vibe coding 流水线创建/回收 git worktree 隔离工作区，
并对指定工作区做结构化检查点提交（commit）与回滚（rollback）。

用途：并行的 pi-vibe-coding 节点共用同一工作树会互相干扰（并发改同一批文件），
本节点给每个分支出独立 worktree，把「并行隔离」变成图结构；commit 动作把
「检查点提交」也变成图结构（vibe 编排纪律：主 agent 不碰 git 写操作，
检查点/提交全部由节点完成，2026-11-29 用户确立）。

环境变量（flowx.json env 注入，WORKTREE_* 优先，兼容 FLOWX_PARAM_*；
不做裸名回退——裸 PATH/HOME 会撞系统环境变量）：
  WORKTREE_REPO           主 git 仓库路径（create/remove 必填；commit/rollback 不需要）
  WORKTREE_ACTION         create（默认）/ remove / commit / rollback
  WORKTREE_BRANCH         分支名，默认 flowx/<FLOWX_WORKFLOW_ID>/<FLOWX_NODE_ID>
  WORKTREE_PATH           落点（create/remove）；commit/rollback 时 = 目标工作区路径
                          （必填，通常整值绑定上游 WT 节点的 {{ WT.path }}）
  WORKTREE_DELETE_BRANCH  remove 时是否同时删分支，默认 0
  WORKTREE_MESSAGE        commit 时的提交信息，留空默认 "ckpt: <FLOWX_NODE_ID>"
  WORKTREE_TARGET         rollback 时的目标 commit sha（可绑 {{ Ckpt.commit }}）

commit 语义（检查点）：
  - 工作区有改动（含 untracked；.pi-vibe 会话目录靠 .gitignore 天然排除，
    不能用 pathspec 排除——git add 对被 ignore 的显式 pathspec 直接报错，
    exec 2151 实锤）→ git add -A && git commit，status=committed；
  - 无改动 → 幂等跳过提交，status=clean，commit 回显当前 HEAD sha——
    回滚 reset --hard 到它效果一致（工作区本来就干净）。

rollback 语义（回滚到检查点，幂等）：
  - 校验 target 是合法 commit（手误 sha 直接报错，不静默失败）；
  - git reset --hard <target> + git clean -fd 清未跟踪的失败残留
    （-e .pi-vibe 排除 pi 会话目录，保留终端接管与审计）；
  - status=rolled-back，commit 回显回滚后的 HEAD。
"""
import json
import os
import re
import subprocess
import sys


def param(name, default=""):
    # 无裸名回退：裸 PATH/HOME 等会撞上系统环境变量（血泪教训），
    # 只认 WORKTREE_* 与 FLOWX_PARAM_* 两个前缀。
    for key in ("WORKTREE_" + name.upper(), "FLOWX_PARAM_" + name.upper()):
        v = os.environ.get(key)
        if v:
            return v
    return default


def log(msg):
    print(f"[git-worktree] {msg}", flush=True)


def log_error(msg):
    print(f"[flowx:error] [git-worktree] {msg}", flush=True)


def git(repo, *args, check=True):
    r = subprocess.run(["git", "-C", repo, *args],
                       capture_output=True, text=True, timeout=60)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败: {r.stderr.strip()}")
    return r


def branch_exists(repo, branch):
    return git(repo, "rev-parse", "--verify", "--quiet", branch,
               check=False).returncode == 0


def worktree_paths(repo):
    """已注册 worktree 的落点集合。"""
    out = git(repo, "worktree", "list", "--porcelain").stdout
    return {
        line[len("worktree "):]
        for line in out.splitlines() if line.startswith("worktree ")
    }


def emit(path, branch, commit, status):
    print("```flowx-yaml")
    for k, v in {"path": path, "branch": branch, "commit": commit,
                 "status": status}.items():
        print(f"{k}: {json.dumps(str(v), ensure_ascii=False)}")
    print("```")
    sys.stdout.flush()


def is_git_repo(path):
    return (os.path.isdir(path)
            and git(path, "rev-parse", "--git-dir", check=False).returncode == 0)


def worktree_dirty(path):
    """工作区是否有需检查点的改动（.pi-vibe 已被 .gitignore 忽略，
    status 天然不显示它；与 add -A 同口径，不用 pathspec 排除）。"""
    out = git(path, "status", "--porcelain").stdout
    return bool(out.strip())


def do_commit(path, message):
    """检查点提交：有改动才提交（幂等，排除 .pi-vibe），返回 (branch, commit, status)。"""
    branch = git(path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if not message:
        node_id = os.environ.get("FLOWX_NODE_ID", "") or "flowx"
        message = f"ckpt: {node_id}"
    if worktree_dirty(path):
        # .pi-vibe 靠 .gitignore 排除（vibe 仓库约定已 ignore）：不能用
        # `:!` pathspec 排除——.pi-vibe 被 ignore 时 git add 对显式命中的
        # pathspec 会报 "paths are ignored" 直接失败（exec 2151 实锤）；
        # 也不要加 -f（会把会话目录吞进提交）。gitignore 本身就会跳过它。
        git(path, "add", "-A")
        git(path, "commit", "-m", message)
        status = "committed"
        log(f"已提交检查点: {message}")
    else:
        status = "clean"
        log("工作区无改动，跳过提交（幂等）")
    commit = git(path, "rev-parse", "HEAD").stdout.strip()
    log(f"HEAD: {commit} (branch={branch})")
    return branch, commit, status


def do_rollback(path, target):
    """回滚到检查点：reset --hard + 清未跟踪残留（保留 .pi-vibe 会话），幂等。

    clean -e .pi-vibe：pi-vibe-coding 的会话/状态目录是 untracked 的，
    回滚清场时保留它（终端接管 resume_command 与审计仍可用；
    pi 1.2.0 起每次运行全新会话，保留旧会话无副作用）。
    """
    if git(path, "rev-parse", "--verify", "--quiet",
           f"{target}^{{commit}}", check=False).returncode != 0:
        raise RuntimeError(f"回滚目标不是合法 commit: {target}")
    git(path, "reset", "--hard", target)
    git(path, "clean", "-fd", "-e", ".pi-vibe")
    branch = git(path, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    commit = git(path, "rev-parse", "HEAD").stdout.strip()
    log(f"已回滚: {branch} -> {commit} (target={target})")
    return branch, commit, "rolled-back"


def main():
    action = (param("action") or "create").strip()
    branch = param("branch").strip()
    path = param("path").strip()
    delete_branch = param("delete_branch", "0").strip() == "1"
    message = param("message").strip()
    if action not in ("create", "remove", "commit", "rollback"):
        log_error(f"未知 action: {action}（支持 create/remove/commit/rollback）")
        sys.exit(1)

    if action in ("commit", "rollback"):
        # commit/rollback 只作用于 path 指定的工作区（它是独立 git 工作树，不需要 repo）。
        if not path:
            log_error(f"action={action} 需要 path（目标 worktree 路径，可绑 {{{{ WT.path }}}}")
            sys.exit(1)
        path = os.path.abspath(os.path.expanduser(path))
        if not is_git_repo(path):
            log_error(f"不是 git 仓库: {path}")
            sys.exit(1)
        if action == "commit":
            branch, commit, status = do_commit(path, message)
        else:
            target = param("target").strip()
            if not target:
                log_error("action=rollback 需要 target（回滚目标 commit sha，可绑 {{ Ckpt.commit }}）")
                sys.exit(1)
            branch, commit, status = do_rollback(path, target)
        emit(path, branch, commit, status)
        return

    # ---- create / remove：需要主仓库 ----
    repo = os.path.abspath(os.path.expanduser(param("repo")))
    if not os.path.isdir(repo):
        log_error(f"仓库不存在: {repo}")
        sys.exit(1)
    if git(repo, "rev-parse", "--git-dir", check=False).returncode != 0:
        log_error(f"不是 git 仓库: {repo}")
        sys.exit(1)

    if not branch:
        exec_id = re.sub(r"[^A-Za-z0-9/_-]", "_",
                         os.environ.get("FLOWX_WORKFLOW_ID", "") or "manual")
        node_id = re.sub(r"[^A-Za-z0-9/_-]", "_",
                         os.environ.get("FLOWX_NODE_ID", "") or "adhoc")
        branch = f"flowx/{exec_id}/{node_id}"
    if not path:
        flat = branch.replace("/", "__")
        path = os.path.join(repo, ".flowx", "worktrees", flat)
    path = os.path.abspath(os.path.expanduser(path))

    status, commit = "", ""
    if action == "create":
        registered = worktree_paths(repo)
        if os.path.exists(os.path.join(path, ".git")) and path in registered:
            status = "reused"
            log(f"worktree 已存在，复用: {path} (branch={branch})")
        else:
            if os.path.lexists(path):
                log_error(f"落点已存在但不是已注册的 worktree: {path}（请先清理或换 path）")
                sys.exit(1)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if branch_exists(repo, branch):
                git(repo, "worktree", "add", path, branch)
                log(f"已检出已有分支: {branch} -> {path}")
            else:
                git(repo, "worktree", "add", "-b", branch, path)
                log(f"已新建分支: {branch} -> {path}")
            status = "created"
        commit = git(path, "rev-parse", "HEAD").stdout.strip()
        log(f"HEAD: {commit}")
    elif action == "remove":
        if os.path.exists(os.path.join(path, ".git")):
            git(repo, "worktree", "remove", "--force", path)
            log(f"已回收 worktree: {path}")
        else:
            log(f"worktree 不存在，跳过回收: {path}")
        if delete_branch and branch_exists(repo, branch):
            git(repo, "branch", "-D", branch)
            log(f"已删除分支: {branch}")
        status = "removed"

    emit(path, branch, commit, status)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log_error(f"节点异常: {e}")
        sys.exit(1)

#!/usr/bin/env python3
"""git-worktree 节点：为 vibe coding 流水线创建/回收 git worktree 隔离工作区。

用途：并行的 pi-vibe-coding 节点共用同一工作树会互相干扰（并发改同一批文件），
本节点给每个分支出独立 worktree，把「并行隔离」从口头约定变成图结构。

环境变量（flowx.json env 注入，WORKTREE_* 优先，兼容 FLOWX_PARAM_*；
不做裸名回退——裸 PATH/HOME 会撞系统环境变量）：
  WORKTREE_REPO           主 git 仓库路径（必填）
  WORKTREE_ACTION         create（默认）/ remove
  WORKTREE_BRANCH         分支名，默认 flowx/<FLOWX_WORKFLOW_ID>/<FLOWX_NODE_ID>
  WORKTREE_PATH           落点，默认 <repo>/.flowx/worktrees/<分支名扁平化>
  WORKTREE_DELETE_BRANCH  remove 时是否同时删分支，默认 0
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


def main():
    repo = os.path.abspath(os.path.expanduser(param("repo")))
    action = (param("action") or "create").strip()
    branch = param("branch").strip()
    path = param("path").strip()
    delete_branch = param("delete_branch", "0").strip() == "1"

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
    else:
        log_error(f"未知 action: {action}（支持 create/remove）")
        sys.exit(1)

    print("```flowx-yaml")
    for k, v in {"path": path, "branch": branch, "commit": commit,
                 "status": status}.items():
        print(f"{k}: {json.dumps(str(v), ensure_ascii=False)}")
    print("```")
    sys.stdout.flush()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log_error(f"节点异常: {e}")
        sys.exit(1)

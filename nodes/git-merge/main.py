#!/usr/bin/env python3
"""git-merge 节点：把指定分支合回主仓库目标分支（vibe coding 流水线交付收尾）。

环境变量（flowx.json env 注入，MERGE_* 优先，兼容 FLOWX_PARAM_*；
不做裸名回退——裸名会撞系统环境变量）：
  MERGE_REPO           主 git 仓库路径（必填）
  MERGE_BRANCH         要合入的分支名（必填）
  MERGE_TARGET_BRANCH  目标分支，留空 = repo 当前分支
  MERGE_SQUASH         1 = --squash 后单提交，默认 0
  MERGE_MESSAGE        合并提交信息，留空自动生成
  MERGE_REMOVE_AFTER   1 = 合并成功后回收 <repo>/.flowx/worktrees/ 下该分支的
                       干净 worktree 并 git branch -d，默认 0

行为：
  前置校验 repo 存在 / branch 存在 / 主仓库工作区干净（merge 改主仓库现场，必须保护）。
  冲突：先收集冲突文件清单（git diff --name-only --diff-filter=U），
  再 merge --abort 恢复现场，节点失败、错误信息逐行列出冲突文件——
  编排器据此派集成节点反向合并解冲突后重跑本节点。
"""
import json
import os
import subprocess
import sys


def param(name, default=""):
    # 无裸名回退：裸 PATH/HOME 等会撞上系统环境变量（血泪教训），
    # 只认 MERGE_* 与 FLOWX_PARAM_* 两个前缀。
    for key in ("MERGE_" + name.upper(), "FLOWX_PARAM_" + name.upper()):
        v = os.environ.get(key)
        if v:
            return v
    return default


def log(msg):
    print(f"[git-merge] {msg}", flush=True)


def log_error(msg):
    print(f"[flowx:error] [git-merge] {msg}", flush=True)


def git(repo, *args, check=True):
    r = subprocess.run(["git", "-C", repo, *args],
                       capture_output=True, text=True, timeout=60)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败: {r.stderr.strip()}")
    return r


def branch_exists(repo, branch):
    return git(repo, "rev-parse", "--verify", "--quiet", branch,
               check=False).returncode == 0


def is_clean(path):
    return git(path, "status", "--porcelain").stdout.strip() == ""


def worktree_of_branch(repo, branch):
    """返回检出该分支的 worktree 落点，没有则 None。"""
    out = git(repo, "worktree", "list", "--porcelain").stdout
    path = None
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):]
        elif line.startswith("branch ") and path:
            if line[len("branch "):] == f"refs/heads/{branch}":
                return path
    return None


def fail(msg, lines=None):
    log_error(msg)
    for ln in lines or []:
        log_error(f"  {ln}")
    sys.exit(1)


def main():
    repo = os.path.abspath(os.path.expanduser(param("repo")))
    branch = param("branch").strip()
    target = param("target_branch").strip()
    squash = param("squash", "0").strip() == "1"
    message = param("message").strip()
    remove_after = param("remove_after", "0").strip() == "1"

    # ---- 前置校验 ----
    if not branch:
        fail("branch 参数为空（通常绑 {{ WT.branch }}）")
    if not os.path.isdir(repo):
        fail(f"仓库不存在: {repo}")
    if git(repo, "rev-parse", "--git-dir", check=False).returncode != 0:
        fail(f"不是 git 仓库: {repo}")
    if not branch_exists(repo, branch):
        fail(f"分支不存在: {branch}")
    if target and not branch_exists(repo, target):
        fail(f"目标分支不存在: {target}")
    if not is_clean(repo):
        dirty = git(repo, "status", "--porcelain").stdout.strip().splitlines()
        fail(f"主仓库工作区不干净，merge 会改动它，必须先提交或 stash 保护现场: {repo}",
             dirty[:20])

    # ---- 切到目标分支 ----
    if target:
        git(repo, "checkout", target)
        log(f"已切换到目标分支: {target}")
    else:
        target = git(repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
        log(f"目标分支（当前分支）: {target}")
    if target == branch:
        fail(f"目标分支与被合分支相同: {branch}")

    if not message:
        message = (f"merge: squash {branch} into {target}" if squash
                   else f"merge: {branch} into {target}")

    # ---- 合并 ----
    if squash:
        r = git(repo, "merge", "--squash", branch, check=False)
    else:
        r = git(repo, "merge", "--no-edit", "-m", message, branch, check=False)
    if r.returncode != 0:
        conflicts = git(repo, "diff", "--name-only", "--diff-filter=U",
                        check=False).stdout.split()
        git(repo, "merge", "--abort", check=False)
        git(repo, "reset", "--hard", "HEAD", check=False)  # squash 无 MERGE_HEAD 时的兜底
        fail(f"合并冲突（已 merge --abort 恢复现场）: {branch} -> {target}，"
             f"冲突文件 {len(conflicts)} 个；请派集成节点反向合并解冲突后重跑本节点",
             conflicts + [r.stderr.strip()] if r.stderr.strip() else conflicts)
    if squash:
        git(repo, "commit", "-m", message)
    log(r.stdout.strip() or f"merged {branch} -> {target}")

    commit = git(repo, "rev-parse", "HEAD").stdout.strip()
    log(f"HEAD: {commit}")

    # ---- 可选：回收 worktree + 删分支 ----
    if remove_after:
        wt_root = os.path.realpath(os.path.join(repo, ".flowx", "worktrees"))
        wt = worktree_of_branch(repo, branch)
        if not wt:
            log(f"分支 {branch} 无已注册 worktree，跳过回收")
        elif not os.path.realpath(wt).startswith(wt_root + os.sep):
            log(f"worktree 不在 {wt_root} 下，跳过回收: {wt}")
        elif not is_clean(wt):
            log(f"worktree 工作区不干净，跳过回收: {wt}")
        else:
            git(repo, "worktree", "remove", wt)
            log(f"已回收 worktree: {wt}")
            # squash 合并后 git 不认为分支已 merged，-d 会拒——此时降级 -D 并明示。
            rb = git(repo, "branch", "-d", branch, check=False)
            if rb.returncode != 0 and squash:
                git(repo, "branch", "-D", branch)
                log(f"已删除分支（squash 合并，-D 强制）: {branch}")
            elif rb.returncode != 0:
                log(f"删分支失败（保留，可手动处理）: {rb.stderr.strip()}")
            else:
                log(f"已删除分支: {branch}")

    print("```flowx-yaml")
    for k, v in {"commit": commit, "status": "merged",
                 "branch": branch, "target_branch": target}.items():
        print(f"{k}: {json.dumps(str(v), ensure_ascii=False)}")
    print("```")
    sys.stdout.flush()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        log_error(f"节点异常: {e}")
        sys.exit(1)

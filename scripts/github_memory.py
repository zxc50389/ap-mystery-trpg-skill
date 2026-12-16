#!/usr/bin/env python3
"""Explicit GitHub backup of v2 saves; Git stores history and sync ancestry."""
import argparse
import os
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import memory


BRANCH = "ap-mystery-saves"
REMOTE_REF = "refs/remotes/origin/" + BRANCH


def git(repo, *args, check=True):
    env = os.environ.copy()
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    try:
        result = subprocess.run(
            ["git", "-c", "core.autocrlf=false", *args], cwd=repo,
            env=env, text=True, encoding="utf-8", capture_output=True, timeout=45,
        )
    except FileNotFoundError:
        raise SystemExit("需要安裝 Git；本地記憶未改變。")
    except subprocess.TimeoutExpired:
        raise SystemExit("Git 操作超時；本地記憶保留。請檢查網路後重試。")
    if check and result.returncode:
        raise SystemExit(f"Git 操作失敗（{args[0]}）: {(result.stderr or result.stdout).strip()}\n本地記憶保留；不會強制推送或自動合併存檔。")
    return result


def github_url(repo, transport="https"):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+", repo):
        raise SystemExit("--repo 請使用 GitHub 的 使用者名稱/倉庫名，不要填寫 URL 或 Token。")
    if repo.split("/")[1] in {".", ".."}:
        raise SystemExit("倉庫名無效。")
    return f"git@github.com:{repo}.git" if transport == "ssh" else f"https://github.com/{repo}.git"


def configure(data_dir, url):
    cache = Path(data_dir) / "github-cache"
    if cache.exists():
        if not (cache / ".git").is_dir():
            raise SystemExit(f"目錄已存在且不是存檔倉庫: {cache}")
        old = git(cache, "remote", "get-url", "origin").stdout.strip()
        if old != url:
            raise SystemExit("此資料目錄已配置其他倉庫。請使用另一個 --data-dir，避免混用團檔。")
        return cache
    cache.mkdir(parents=True)
    git(cache, "init", "--quiet")
    git(cache, "symbolic-ref", "HEAD", f"refs/heads/{BRANCH}")
    git(cache, "remote", "add", "origin", url)
    return cache


def repository(data_dir):
    cache = Path(data_dir) / "github-cache"
    if not (cache / ".git").is_dir():
        raise SystemExit("尚未配置 GitHub 存檔。先執行 init --repo 使用者名稱/倉庫名。")
    if git(cache, "symbolic-ref", "--short", "HEAD").stdout.strip() != BRANCH:
        raise SystemExit(f"存檔快取不在 {BRANCH} 分支；請先檢查快取倉庫。")
    return cache


def revision(cache, ref):
    result = git(cache, "rev-parse", "--verify", ref, check=False)
    return result.stdout.strip() if result.returncode == 0 else None


def fetch_remote(cache):
    listed = git(cache, "ls-remote", "--heads", "origin", f"refs/heads/{BRANCH}").stdout
    if not listed.strip():
        return None
    git(cache, "fetch", "--quiet", "--no-tags", "origin", f"refs/heads/{BRANCH}:{REMOTE_REF}")
    return revision(cache, REMOTE_REF)


def save_relative_path(name):
    return f"saves/{memory.slugify(name)}.apmsave.json"


def campaign_ref(name):
    return f"refs/coc-campaigns/{memory.slugify(name)}"


def blob(cache, ref, path):
    if not ref:
        return None
    entry = git(cache, "ls-tree", ref, "--", path).stdout
    if not entry:
        return None
    if entry.split()[0] != "100644":
        raise SystemExit("雲端存檔必須是普通 JSON 檔案，不能是連結或可執行檔案。")
    return git(cache, "show", f"{ref}:{path}").stdout


def require_clean(cache):
    if git(cache, "status", "--porcelain").stdout.strip():
        raise SystemExit(f"存檔快取有未提交改動，請先檢查: {cache}。不會清理或覆蓋這些檔案。")


def advance(cache, remote):
    require_clean(cache)
    if remote:
        if revision(cache, "HEAD"):
            git(cache, "merge", "--ff-only", "--no-edit", remote)
        else:
            git(cache, "checkout", "--quiet", "-B", BRANCH, remote)


def push(data_dir, name, include_keeper=False):
    if not include_keeper:
        raise SystemExit("完整存檔包含 Keeper 秘密與全部劇情。確認目標及公開範圍後，加 --include-keeper 上傳。公開 fork 的所有分支都公開。")
    cache = repository(data_dir)
    require_clean(cache)
    path = save_relative_path(name)
    # Keep writers out while preparing the exact state being uploaded.
    with memory.MemoryLock(data_dir, name):
        current = memory.load_memory(data_dir, name)
        if current["meta"]["campaign"] != name:
            raise SystemExit("團名對應的檔名與另一個團衝突；請先為團檔改名。")
        remote = fetch_remote(cache)
        base = revision(cache, campaign_ref(name))
        remote_save = blob(cache, remote, path)
        base_save = blob(cache, base, path)
        if remote_save != base_save:
            raise SystemExit("雲端同團存檔已變化，或本機從未同步過該團。先下載檢查；需要保留兩條劇情時，將本地存檔匯入為另一個團名。沒有上傳。")
        head = revision(cache, "HEAD")
        if head:
            pending = (git(cache, "-c", "core.quotePath=false", "diff", "--name-only", remote, head).stdout
                       if remote else git(cache, "-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", head).stdout)
            if any(p != path for p in pending.splitlines()):
                # Remote-only changes are safe to fast-forward; local outgoing changes are not.
                if not remote or git(cache, "merge-base", "--is-ancestor", head, remote, check=False).returncode:
                    raise SystemExit("快取還有其他團檔的未上傳變更，請先處理原團，避免順帶上傳。")
        advance(cache, remote)
        git(cache, "var", "GIT_AUTHOR_IDENT")
        git(cache, "var", "GIT_COMMITTER_IDENT")
        if (cache / "saves").is_symlink():
            raise SystemExit("存檔目錄不能是符號連結。")
        memory.refresh_summaries(current)
        memory.write_save_file(cache, current, path, force=True)
        git(cache, "add", "--", path)
        diff = git(cache, "diff", "--cached", "--quiet", "--", path, check=False)
        if diff.returncode == 1:
            git(cache, "commit", "--quiet", "--only", "-m", f"Save campaign: {name}", "--", path)
        elif diff.returncode:
            raise SystemExit(f"無法檢查待上傳改動: {diff.stderr.strip()}")
        # An ordinary push rejects a remote race; never force-push or auto-resolve JSON.
        git(cache, "push", "origin", f"HEAD:refs/heads/{BRANCH}")
        head = revision(cache, "HEAD")
        git(cache, "update-ref", campaign_ref(name), head)
    return path, head


def decode_save(data_dir, content):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "download.apmsave.json"
        path.write_text(content, encoding="utf-8")
        try:
            loaded, _ = memory.read_save_file(data_dir, str(path))
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            raise SystemExit(f"雲端存檔結構無效: {exc}")
    return loaded


def pull(data_dir, name, replace_local=False):
    cache = repository(data_dir)
    require_clean(cache)
    remote = fetch_remote(cache)
    content = blob(cache, remote, save_relative_path(name))
    if content is None:
        raise SystemExit(f"雲端 {BRANCH} 分支沒有這個團的存檔。")
    incoming = decode_save(data_dir, content)
    if incoming["meta"]["campaign"] != name:
        raise SystemExit("雲端檔案的實際團名不匹配；沒有匯入。")
    head = revision(cache, "HEAD")
    if head and git(cache, "merge-base", "--is-ancestor", head, remote, check=False).returncode:
        raise SystemExit("快取中有未上傳或分歧的提交，先檢查並保留這些進度；沒有覆蓋本地記憶。")
    with memory.MemoryLock(data_dir, name):
        target, _ = memory.memory_paths(data_dir, name)
        if target.exists() and not replace_local:
            raise SystemExit("本地已有同名團檔。確認用雲端替換後加 --replace-local；替換前會自動備份。")
        advance(cache, remote)
        backup = None
        if target.exists():
            current = memory.load_memory(data_dir, name)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            backup, _ = memory.write_save_file(data_dir, current, f"saves/{memory.slugify(name)}_before_github_{stamp}.apmsave.json")
        memory.save_memory(data_dir, incoming, preserve_summaries=True)
        git(cache, "update-ref", campaign_ref(name), remote)
    return backup


def list_cloud(data_dir):
    cache = repository(data_dir)
    remote = fetch_remote(cache)
    if not remote:
        return []
    paths = git(cache, "-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", remote, "--", "saves/").stdout
    return [p for p in paths.splitlines() if p.endswith(".apmsave.json")]


def main():
    if memory.telegram_context():
        raise SystemExit("完整團檔同步限離線操作，避免跨群組或公開秘密")
    parser = argparse.ArgumentParser(description="GitHub 團檔：獨立 ap-mystery-saves 分支，顯式上傳/下載")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("init", "status", "list", "push", "pull"):
        p = sub.add_parser(command)
        p.add_argument("--data-dir", default="", help="與 memory.py 使用同一個資料目錄")
        if command == "init":
            p.add_argument("--repo", required=True, help="獨立私有存檔庫或自己的 fork：使用者名稱/倉庫名")
            p.add_argument("--transport", choices=("https", "ssh"), default="https")
        if command in ("push", "pull"):
            p.add_argument("--name", required=True)
        if command == "push":
            p.add_argument("--include-keeper", action="store_true", help="確認上傳包含 Keeper 秘密的完整存檔")
        if command == "pull":
            p.add_argument("--replace-local", action="store_true", help="備份後用雲端替換本地同名團檔")
    args = parser.parse_args()
    data_dir = memory.resolve_data_dir(args)
    with memory.MemoryLock(data_dir, "_github_sync"):
        if args.command == "init":
            cache = configure(data_dir, github_url(args.repo, args.transport))
            print(f"已配置: {args.repo} / {BRANCH}\n快取: {cache}\n僅配置本地，尚未上傳。公開 fork 的團檔也會公開；私密團請指定獨立私有庫。")
        elif args.command == "status":
            cache = repository(data_dir)
            print(f"目標: {git(cache, 'remote', 'get-url', 'origin').stdout.strip()}\n分支: {BRANCH}\n資料目錄: {data_dir}\n快取: {cache}")
        elif args.command == "list":
            print("\n".join(list_cloud(data_dir)) or "雲端暫無存檔。")
        elif args.command == "push":
            path, commit = push(data_dir, args.name, args.include_keeper)
            print(f"已上傳: {BRANCH}/{path}\nGit commit: {commit}")
        elif args.command == "pull":
            backup = pull(data_dir, args.name, args.replace_local)
            print(f"已下載並匯入: {args.name}")
            if backup:
                print(f"覆蓋前的本地備份: {backup}")


if __name__ == "__main__":
    main()

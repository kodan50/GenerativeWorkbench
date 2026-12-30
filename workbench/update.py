"""`workbench update`: bring this copy of the program up to date from its git repository. Models, pictures and settings are never touched.

Two kinds of copy:
  checkout   the folder is itself a git clone (Linux, or a developer's): fetch the branch and fast-forward. Refuses when files were changed by hand.
  installed  Windows: the installer copied the program here and recorded where it came from in INSTALL.json. The branch is cloned (shallow) into
             cache/ and the installer is run again on this folder. That replaces workbench.cmd, which is still running right now, so a small
             helper starts after this command has ended; its outcome is in cache/update-result.json (`workbench update --status`).
The repository may be private: git uses the person's own credentials and is never allowed to ask a question (nothing here prompts)."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .common import ROOT, Problem, say

INSTALL_FILE = ROOT / "INSTALL.json"
RESULT_FILE = ROOT / "cache" / "update-result.json"
LOG_FILE = ROOT / "cache" / "update.log"
CLONE_DIR = ROOT / "cache" / "update-src"
GIT_ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}


def clean_url(url):
    """The repository address without any user:password@ part, so a token never gets written down or shown."""
    return re.sub(r"(?<=//)[^/@\s]+@", "", str(url or "").strip())


def remove_tree(path):
    """Delete a folder including read-only files (git marks its objects read-only, and on Windows rmtree then stops)."""
    def fix(func, p, *_):
        os.chmod(p, 0o700)
        func(p)
    try:
        shutil.rmtree(path, onexc=fix)
    except TypeError:                        # Python before 3.12
        shutil.rmtree(path, onerror=fix)


def git(args, cwd=None, timeout=300):
    """(exit code, output). Never asks anything. A missing git is a Problem."""
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=GIT_ENV,
                           stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise Problem("git is not installed (or not on PATH), and updating needs it.", code="update_failed", step="git", detail="git not found")
    except subprocess.TimeoutExpired:
        raise Problem("git did not answer in time (is the network up?).", code="update_failed", step="git", detail="timeout")
    return r.returncode, (r.stdout + r.stderr).strip()


def where_from(root=None):
    """{"kind": checkout|installed, "repo", "branch", "commit"} for this copy, or a Problem (code no_source) when it cannot be told."""
    root = Path(root or ROOT)
    if (root / ".git").exists():
        _, repo = git(["remote", "get-url", "origin"], cwd=root)
        _, branch = git(["branch", "--show-current"], cwd=root)
        _, commit = git(["rev-parse", "HEAD"], cwd=root)
        return {"kind": "checkout", "repo": clean_url(repo), "branch": branch, "commit": commit}
    try:
        info = json.loads((root / "INSTALL.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        info = {}
    if not info.get("repo") or not info.get("branch"):
        raise Problem("This copy does not know where it came from (no INSTALL.json), so it cannot update itself. Install it again from a git "
                      "checkout of the repository (setup\\install-windows.ps1), or give --repo and --branch.", code="no_source")
    return {"kind": "installed", "repo": clean_url(info["repo"]), "branch": info["branch"], "commit": info.get("commit", "")}


def latest(repo, branch):
    """The commit the branch is at on the remote."""
    code, out = git(["ls-remote", repo, f"refs/heads/{branch}"], timeout=60)
    if code:
        raise Problem(f"Could not reach {repo} ({out.splitlines()[-1] if out else 'no answer'}). A private repository needs your git "
                      f"credentials to be set up (for example `gh auth login`).", code="update_failed", step="look", detail=out[-300:])
    line = next((l for l in out.splitlines() if l.strip().endswith(f"refs/heads/{branch}")), "")
    if not line:
        raise Problem(f"The repository has no branch called {branch}.", code="update_failed", step="look", detail=f"no branch {branch}")
    return line.split()[0]


def check(branch=None, repo=None):
    try:
        here = where_from()
    except Problem as e:
        if e.code != "no_source" or not (repo and branch):
            raise
        here = {"kind": "installed", "repo": clean_url(repo), "branch": "", "commit": ""}      # told by hand where to get it
    repo, branch = clean_url(repo) or here["repo"], branch or here["branch"]
    newest = latest(repo, branch)
    return {**here, "repo": repo, "target_branch": branch, "latest": newest,
            "newer": newest != here["commit"] or branch != here["branch"], "switching": branch != here["branch"]}


def _pull_checkout(info, branch):
    if branch != info["branch"]:
        raise Problem(f"This is a git checkout on {info['branch']}. To follow {branch}, switch with git yourself.", code="update_failed", step="branch", detail="checkout")
    code, out = git(["status", "--porcelain", "-uno"], cwd=ROOT)
    if out:
        raise Problem("Files of the program were changed by hand here, so it was not updated (nothing was touched). Commit or undo them, "
                      "then update again.", code="update_failed", step="dirty", detail=out[:300])
    code, out = git(["fetch", "origin", branch], cwd=ROOT, timeout=900)
    if code:
        raise Problem(f"git fetch failed: {out[-200:]}", code="update_failed", step="fetch", detail=out[-300:])
    code, out = git(["merge", "--ff-only", "FETCH_HEAD"], cwd=ROOT)
    if code:
        raise Problem("This checkout has commits of its own that the remote does not have, so it cannot be fast-forwarded. Merge or rebase with git.",
                      code="update_failed", step="merge", detail=out[-300:])
    return git(["rev-parse", "HEAD"], cwd=ROOT)[1]


HELPER = r"""
param([string]$WaitFor, [string]$Installer, [string]$Dir, [string]$Clone, [string]$Result, [string]$Log, [string]$Commit, [string]$Branch)
$ErrorActionPreference = 'Continue'
$deadline = (Get-Date).AddSeconds(90)
foreach ($p in ($WaitFor -split ',' | Where-Object { $_ })) { while ((Get-Process -Id ([int]$p) -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 300 } }
Start-Sleep -Milliseconds 500
$out = & powershell -NoProfile -ExecutionPolicy Bypass -File $Installer -InstallDir $Dir -Apply -NoPrompt 2>&1 | Out-String
$ok = ($LASTEXITCODE -eq 0)
Set-Content -LiteralPath $Log -Value $out -Encoding UTF8
$r = [ordered]@{ ok = $ok; commit = $Commit; branch = $Branch; finished = (Get-Date -Format s); log = $Log }
if (-not $ok) { $r.error = ($out.Trim() -split "`n" | Select-Object -Last 3) -join ' ' }
$r | ConvertTo-Json | Set-Content -LiteralPath $Result -Encoding UTF8
Remove-Item -LiteralPath $Clone -Recurse -Force -ErrorAction SilentlyContinue
"""


def spawn_detached(args):
    """Start a program that outlives this command (and its console window), even when whatever started us closes a job object on exit."""
    base = 0x08000000 | 0x00000200      # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP (DETACHED_PROCESS makes a console-less PowerShell exit at once)
    quiet = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    for extra in (0x01000000, 0):        # CREATE_BREAKAWAY_FROM_JOB first; refused when the job does not allow it, then without
        try:
            subprocess.Popen(args, creationflags=base | extra, **quiet)
            return
        except OSError:
            if not extra:
                raise


def _start_installed(info, repo, branch, newest):
    if sys.platform != "win32":
        raise Problem("Only the Windows installer can update an installed copy. On Linux the folder is a git checkout: update it with git.",
                      code="update_failed", step="platform", detail=sys.platform)
    if CLONE_DIR.exists():
        remove_tree(CLONE_DIR)
    CLONE_DIR.parent.mkdir(parents=True, exist_ok=True)
    say(f"Downloading {branch} from {repo} ...")
    code, out = git(["clone", "--depth", "1", "--branch", branch, repo, str(CLONE_DIR)], timeout=900)
    if code:
        raise Problem(f"git clone failed: {out[-200:]}", code="update_failed", step="clone", detail=out[-300:])
    installer = CLONE_DIR / "setup" / "install-windows.ps1"
    if not installer.is_file():
        remove_tree(CLONE_DIR)
        raise Problem("That branch has no setup\\install-windows.ps1, so it cannot be installed from.", code="update_failed", step="installer", detail=branch)
    got = git(["rev-parse", "HEAD"], cwd=CLONE_DIR)[1]
    RESULT_FILE.unlink(missing_ok=True)
    helper = ROOT / "cache" / "update-helper.ps1"
    helper.write_text(HELPER, encoding="utf-8-sig")
    waits = [os.getpid()] + ([os.getppid()] if os.getppid() > 4 else [])
    args = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(helper), "-WaitFor", ",".join(map(str, waits)),
            "-Installer", str(installer), "-Dir", str(ROOT), "-Clone", str(CLONE_DIR), "-Result", str(RESULT_FILE), "-Log", str(LOG_FILE),
            "-Commit", got, "-Branch", branch]
    spawn_detached(args)
    return got


def status():
    try:
        return json.loads(RESULT_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def update(branch=None, repo=None, only_check=False):
    """Returns (data for --json, text for people)."""
    c = check(branch, repo)
    base = {k: c[k] for k in ("kind", "repo", "branch", "commit", "target_branch", "latest", "newer")}
    if only_check or not c["newer"]:
        if not c["newer"]:
            return {**base, "updated": False}, f"Up to date: {c['target_branch']} at {c['commit'][:8]}."
        return {**base, "updated": False}, (f"A newer version of {c['target_branch']} is available ({c['commit'][:8] or 'unknown'} -> {c['latest'][:8]})"
                                            f"{', on another branch than this copy follows' if c['switching'] else ''}. Run: workbench update")
    if c["kind"] == "checkout":
        now = _pull_checkout(c, c["target_branch"])
        return {**base, "updated": True, "commit": now}, f"Updated to {now[:8]} on {c['target_branch']}. Models and pictures were not touched."
    got = _start_installed(c, c["repo"], c["target_branch"], c["latest"])
    return ({**base, "updated": "pending", "commit": got, "result_file": str(RESULT_FILE), "log": str(LOG_FILE)},
            f"Downloaded {c['target_branch']} ({got[:8]}). It is installed as soon as this command ends (a few seconds); models and pictures are kept.\n"
            f"Check the outcome with: workbench update --status")

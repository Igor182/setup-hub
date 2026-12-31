"""Verificação e aplicação de atualizações do Setup Hub via Git local ou GitHub API."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
from typing import Any
import urllib.error
import urllib.request

from core.paths import get_app_dir, is_frozen

REPO_SLUG = "Igor182/setup-hub"
REPO_URL = f"https://github.com/{REPO_SLUG}"
DEFAULT_BRANCH = "main"
APP_VERSION = "0.4.0"


def _run_git(args: list[str], cwd: Path, timeout_s: float = 8.0) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        timeout=timeout_s,
        env=env,
        check=False,
    )


def get_current_version_info(app_dir: Path | None = None) -> dict[str, Any]:
    """Lê informações de versão/commit atual do repositório local ou executável empacotado."""
    root = Path(app_dir) if app_dir is not None else get_app_dir()
    frozen = is_frozen()
    git_dir = root / ".git"
    is_git_repo = (not frozen) and git_dir.exists()

    commit_short = ""
    commit_full = ""
    branch = DEFAULT_BRANCH
    commit_message = ""
    commit_date = ""

    if is_git_repo:
        try:
            r_head = _run_git(["rev-parse", "--short", "HEAD"], root, timeout_s=3.0)
            if r_head.returncode == 0:
                commit_short = r_head.stdout.strip()
            r_full = _run_git(["rev-parse", "HEAD"], root, timeout_s=3.0)
            if r_full.returncode == 0:
                commit_full = r_full.stdout.strip()
            r_branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], root, timeout_s=3.0)
            if r_branch.returncode == 0 and r_branch.stdout.strip() and r_branch.stdout.strip() != "HEAD":
                branch = r_branch.stdout.strip()
            r_log = _run_git(["log", "-1", "--format=%s|%ci", "HEAD"], root, timeout_s=3.0)
            if r_log.returncode == 0 and "|" in r_log.stdout:
                parts = r_log.stdout.strip().split("|", 1)
                commit_message = parts[0].strip()
                commit_date = parts[1].strip()
        except Exception:
            pass

    return {
        "app_version": APP_VERSION,
        "current_commit": commit_short or (f"v{APP_VERSION}" if frozen else "desconhecido"),
        "current_commit_full": commit_full,
        "current_branch": branch,
        "current_message": commit_message,
        "current_date": commit_date,
        "is_git_repo": is_git_repo,
        "is_frozen": frozen,
        "can_auto_update": is_git_repo and not frozen,
        "repo_url": REPO_URL,
    }


def _fetch_github_latest_commit(
    branch: str = DEFAULT_BRANCH,
    *,
    timeout_s: float = 5.0,
) -> dict[str, Any]:
    """Consulta a API pública do GitHub (`commits/<branch>`) como fallback quando git fetch não está disponível."""
    url = f"https://api.github.com/repos/{REPO_SLUG}/commits/{branch}"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "SetupHub-Updater/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    sha = str(data.get("sha") or "").strip()
    commit_obj = data.get("commit") or {}
    msg = str(commit_obj.get("message") or "").splitlines()[0].strip() if commit_obj.get("message") else ""
    date = str(((commit_obj.get("committer") or {}).get("date")) or "").strip()
    return {
        "sha_full": sha,
        "sha_short": sha[:7] if sha else "",
        "message": msg,
        "date": date,
    }


def check_for_updates(
    app_dir: Path | None = None,
    *,
    timeout_s: float = 6.0,
) -> dict[str, Any]:
    """Verifica se há novos commits em `Igor182/setup-hub` (via `git fetch` com fallback na API do GitHub)."""
    root = Path(app_dir) if app_dir is not None else get_app_dir()
    local = get_current_version_info(root)
    branch = local["current_branch"] or DEFAULT_BRANCH

    # 1) Se estiver em um clone Git, tenta `git fetch origin <branch>` primeiro
    if local["is_git_repo"]:
        try:
            r_fetch = _run_git(["fetch", "origin", branch, "--quiet"], root, timeout_s=timeout_s)
            if r_fetch.returncode == 0:
                ref = f"origin/{branch}"
                r_remote_full = _run_git(["rev-parse", ref], root, timeout_s=3.0)
                r_remote_short = _run_git(["rev-parse", "--short", ref], root, timeout_s=3.0)
                r_behind = _run_git(["rev-list", "--count", f"HEAD..{ref}"], root, timeout_s=3.0)
                r_log = _run_git(["log", "-1", "--format=%s|%ci", ref], root, timeout_s=3.0)

                if r_remote_full.returncode == 0:
                    remote_full = r_remote_full.stdout.strip()
                    remote_short = r_remote_short.stdout.strip() or remote_full[:7]
                    behind = int(r_behind.stdout.strip()) if r_behind.returncode == 0 and r_behind.stdout.strip().isdigit() else 0
                    remote_msg, remote_date = "", ""
                    if r_log.returncode == 0 and "|" in r_log.stdout:
                        remote_msg, remote_date = (p.strip() for p in r_log.stdout.strip().split("|", 1))

                    has_update = behind > 0 or (
                        bool(local["current_commit_full"])
                        and bool(remote_full)
                        and local["current_commit_full"] != remote_full
                        and behind > 0
                    )
                    status = "update_available" if has_update else "up_to_date"
                    summary = (
                        f"Nova atualização disponível ({behind} commit(s) à frente): {remote_short} — {remote_msg}"
                        if has_update
                        else f"Você já está na versão mais recente ({local['current_commit']})."
                    )
                    return {
                        **local,
                        "status": status,
                        "latest_commit": remote_short,
                        "latest_commit_full": remote_full,
                        "latest_message": remote_msg,
                        "latest_date": remote_date,
                        "behind_count": behind,
                        "source": "git",
                        "message": summary,
                        "error": None,
                    }
        except Exception:
            # Fallback para API pública do GitHub
            pass

    # 2) Fallback: consulta API pública do GitHub (`commits/main`)
    try:
        remote = _fetch_github_latest_commit(branch=branch, timeout_s=timeout_s)
        remote_full = remote["sha_full"]
        remote_short = remote["sha_short"]
        remote_msg = remote["message"]
        remote_date = remote["date"]

        local_full = local["current_commit_full"]
        if local_full and remote_full:
            is_same = local_full == remote_full or local_full.startswith(remote_short)
            status = "up_to_date" if is_same else "update_available"
        elif local["is_frozen"]:
            status = "update_available"
        else:
            status = "up_to_date" if local["current_commit"] == remote_short else "update_available"

        if status == "up_to_date":
            msg = f"Você já está na versão mais recente ({local['current_commit']})."
        elif local["is_frozen"]:
            msg = (
                f"Último commit no GitHub: {remote_short} — {remote_msg}. "
                f"Para atualizar o executável Windows, atualize o repositório e rode .\\build.ps1."
            )
        else:
            msg = f"Nova atualização disponível no GitHub: {remote_short} — {remote_msg}"

        return {
            **local,
            "status": status,
            "latest_commit": remote_short,
            "latest_commit_full": remote_full,
            "latest_message": remote_msg,
            "latest_date": remote_date,
            "behind_count": 0 if status == "up_to_date" else 1,
            "source": "github_api",
            "message": msg,
            "error": None,
        }
    except Exception as exc:
        return {
            **local,
            "status": "error",
            "latest_commit": "",
            "latest_commit_full": "",
            "latest_message": "",
            "latest_date": "",
            "behind_count": 0,
            "source": "github_api",
            "message": f"Erro ao verificar atualizações: {exc}",
            "error": str(exc),
        }


def apply_update(
    app_dir: Path | None = None,
    *,
    timeout_s: float = 15.0,
) -> dict[str, Any]:
    """Aplica atualização via `git pull --ff-only` em clones Git, ou orienta recompilação no `.exe`."""
    root = Path(app_dir) if app_dir is not None else get_app_dir()
    before = get_current_version_info(root)

    if before["is_frozen"]:
        return {
            "ok": False,
            "updated": False,
            "needs_restart": False,
            "manual_required": True,
            "repo_url": REPO_URL,
            "previous_commit": before["current_commit"],
            "current_commit": before["current_commit"],
            "message": (
                "Você está executando o SetupHub.exe compilado. "
                "Atualize o repositório via Git e execute .\\build.ps1 para recompilar o executável."
            ),
            "error": None,
        }

    if not before["is_git_repo"]:
        return {
            "ok": False,
            "updated": False,
            "needs_restart": False,
            "manual_required": True,
            "repo_url": REPO_URL,
            "previous_commit": before["current_commit"],
            "current_commit": before["current_commit"],
            "message": f"Instalação fora de um clone Git. Baixe ou clone novamente em {REPO_URL}.",
            "error": "Diretório .git não encontrado.",
        }

    branch = before["current_branch"] or DEFAULT_BRANCH
    try:
        r_pull = _run_git(["pull", "--ff-only", "origin", branch], root, timeout_s=timeout_s)
    except Exception as exc:
        return {
            "ok": False,
            "updated": False,
            "needs_restart": False,
            "manual_required": False,
            "repo_url": REPO_URL,
            "previous_commit": before["current_commit"],
            "current_commit": before["current_commit"],
            "message": f"Falha ao executar git pull: {exc}",
            "error": str(exc),
        }

    if r_pull.returncode != 0:
        err_out = (r_pull.stderr or r_pull.stdout or "").strip()
        return {
            "ok": False,
            "updated": False,
            "needs_restart": False,
            "manual_required": True,
            "repo_url": REPO_URL,
            "previous_commit": before["current_commit"],
            "current_commit": before["current_commit"],
            "message": (
                "Não foi possível aplicar fast-forward automaticamente "
                "(possíveis alterações locais pendentes)."
            ),
            "error": err_out or f"git pull retornou código {r_pull.returncode}",
        }

    after = get_current_version_info(root)
    changed = (
        bool(before["current_commit_full"])
        and bool(after["current_commit_full"])
        and before["current_commit_full"] != after["current_commit_full"]
    )

    return {
        "ok": True,
        "updated": changed,
        "needs_restart": changed,
        "manual_required": False,
        "repo_url": REPO_URL,
        "previous_commit": before["current_commit"],
        "current_commit": after["current_commit"],
        "message": (
            f"Atualizado de {before['current_commit']} para {after['current_commit']}! "
            "Reinicie o Setup Hub para aplicar as alterações."
            if changed
            else f"O repositório já estava atualizado ({after['current_commit']})."
        ),
        "error": None,
    }

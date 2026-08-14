from __future__ import annotations
import json, os, shutil, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: str | Path, data: Any) -> Path:
    p = Path(path).expanduser().resolve() if not isinstance(path, Path) else path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    return p


def read_json(path: str | Path) -> dict[str, Any]:
    p = Path(path).expanduser().resolve()
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object: {p}")
    return data


def emit(data: Any, out: str = "") -> int:
    if out:
        p = write_json(out, data)
        if isinstance(data, dict): data.setdefault("artifact", str(p))
    print(json.dumps(data, indent=2, ensure_ascii=False, default=str))
    return 0 if not isinstance(data, dict) or data.get("ok", True) else 1


def which(name: str) -> str:
    return shutil.which(name) or ""


def run(cmd: list[str], *, cwd: str | Path | None = None, input_text: str = "", timeout: int = 600, extra_env: dict[str, str] | None = None) -> dict[str, Any]:
    try:
        env = os.environ.copy(); env.update({str(k): str(v) for k, v in (extra_env or {}).items()})
        p = subprocess.run(cmd, cwd=str(cwd or ROOT), input=input_text or None, text=True,
                           capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
        return {"ok": p.returncode == 0, "returncode": p.returncode, "command": cmd,
                "stdout": p.stdout, "stderr": p.stderr}
    except subprocess.TimeoutExpired as exc:
        return {"ok": False, "returncode": 124, "command": cmd, "stdout": exc.stdout or "", "stderr": f"Timed out after {timeout}s"}
    except Exception as exc:
        return {"ok": False, "returncode": 1, "command": cmd, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


def codex_status() -> dict[str, Any]:
    codex = which("codex")
    if not codex:
        return {"ok": False, "installed": False, "message": "Codex CLI is not in PATH."}
    status = run([codex, "login", "status"], timeout=20)
    return {"ok": status["ok"], "installed": True, "path": codex,
            "login": {k: status[k] for k in ("ok", "returncode", "stdout", "stderr")}}


def configure_codex_mcp(headless: bool = False) -> dict[str, Any]:
    codex = which("codex")
    if not codex:
        return {"ok": False, "message": "Codex CLI not found. Install/authenticate Codex, then rerun configure-mcp."}
    listing = run([codex, "mcp", "list"], timeout=30)
    already = "playwright" in ((listing.get("stdout") or "") + (listing.get("stderr") or "")).lower()
    action = {"ok": True, "skipped": True, "message": "Playwright MCP already registered in Codex."}
    if not already:
        cmd = [codex, "mcp", "add", "playwright", "--", "npx", "-y", "@playwright/mcp@latest"]
        if headless: cmd.append("--headless")
        action = run(cmd, timeout=120)
    config = ROOT / ".codex" / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    args = '["-y", "@playwright/mcp@latest"' + (', "--headless"' if headless else '') + ']'
    config.write_text('[mcp_servers.playwright]\ncommand = "npx"\nargs = ' + args + '\nstartup_timeout_sec = 30\ntool_timeout_sec = 120\nenabled = true\n', encoding='utf-8')
    return {"ok": bool(action.get("ok")), "codex_mcp_list": listing, "registration": action,
            "project_config": str(config), "headless": headless}


def codex_exec(prompt: str, *, cwd: str | Path, sandbox: str = "read-only", timeout: int = 900) -> dict[str, Any]:
    codex = which("codex")
    if not codex:
        return {"ok": False, "message": "Codex CLI not found in PATH. Run setup and codex login first."}
    cmd = [codex, "exec", "--skip-git-repo-check", "--sandbox", sandbox, "--json", "-"]
    return run(cmd, cwd=cwd, input_text=prompt, timeout=timeout)


def doctor(role: str, framework: str = "") -> dict[str, Any]:
    framework_path = str(Path(framework).expanduser().resolve()) if framework else ""
    checks = {
        "python": {"ok": sys.version_info >= (3, 11), "version": sys.version.split()[0]},
        "node": {"ok": bool(which("node")), "path": which("node")},
        "npm": {"ok": bool(which("npm")), "path": which("npm")},
        "npx": {"ok": bool(which("npx")), "path": which("npx")},
        "codex": codex_status(),
        "playwright_mcp_project_config": {"ok": (ROOT/'.codex'/'config.toml').exists(), "path": str(ROOT/'.codex'/'config.toml')},
        "framework": {"ok": (not framework or Path(framework_path).exists()), "path": framework_path},
    }
    # Codex authentication is recommended but not required for deterministic fallback commands.
    hard = [checks["python"]["ok"], checks["node"]["ok"], checks["npm"]["ok"], checks["npx"]["ok"], checks["framework"]["ok"]]
    return {"ok": all(hard), "role": role, "generated_at": now(), "checks": checks,
            "message": "Environment is ready for deterministic Playwright work; Codex/MCP readiness is reported separately."}

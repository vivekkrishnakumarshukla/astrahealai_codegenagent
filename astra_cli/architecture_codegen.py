from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .common import ARTIFACTS, codex_exec, run, write_json
from .framework_architecture import architecture_prompt, validate_changed_paths

_IGNORED = {'node_modules', '.git', 'playwright-report', 'test-results', 'reports', 'coverage', '.qa-cache', '.aiqa-history', 'dist', 'build'}
_FOUNDATION_NAMES = {
    'package.json', 'package-lock.json', 'playwright.config.ts', 'playwright.config.js',
    'tsconfig.json', 'cucumber.js', 'cucumber.mjs', 'cucumber.config.js',
}


def _rel(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _tracked_files(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    for p in root.rglob('*'):
        if not p.is_file():
            continue
        rel = _rel(p, root)
        if any(part in _IGNORED for part in Path(rel).parts):
            continue
        try:
            result[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        except Exception:
            continue
    return result


def _copy_baseline(root: Path, rels: list[str], backup: Path) -> None:
    for rel in rels:
        src = root / rel
        if not src.exists() or not src.is_file():
            continue
        dst = backup / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def _restore(root: Path, before: dict[str, str], after: dict[str, str], backup: Path) -> dict[str, Any]:
    restored, deleted = [], []
    changed = sorted(set(before) | set(after))
    for rel in changed:
        old_hash, new_hash = before.get(rel), after.get(rel)
        if old_hash == new_hash:
            continue
        target = root / rel
        baseline = backup / rel
        if old_hash is None:
            if target.exists():
                target.unlink()
                deleted.append(rel)
        elif baseline.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(baseline, target)
            restored.append(rel)
    return {'restored': restored, 'deleted_new_files': deleted}


def _foundation_change(rel: str) -> bool:
    p = Path(rel)
    if p.name in _FOUNDATION_NAMES:
        return True
    low = rel.lower().replace('\\', '/')
    return low.endswith('/base.page.ts') or low.endswith('/test-fixture.ts') or '/reporters/' in low


def _playwright_list(root: Path, specs: list[str], module: str) -> dict[str, Any]:
    if not specs:
        return {'ok': False, 'skipped': False, 'reason': 'Codex did not create or modify a .spec.ts file.'}
    local = root / 'node_modules' / '.bin' / ('playwright.cmd' if os.name == 'nt' else 'playwright')
    if local.exists():
        cmd = [str(local), 'test', *specs, '--list']
    elif not (root / 'node_modules' / '@playwright' / 'test').exists():
        return {'ok': None, 'skipped': True, 'reason': 'Target framework dependencies are not installed; architecture checks passed but Playwright --list could not be executed.'}
    else:
        cmd = ['npx', '--no-install', 'playwright', 'test', *specs, '--list']
    if module:
        cmd.append(f'--project={module}')
    env = os.environ.copy()
    env['ASTRAHEAL_PLAYWRIGHT_DISCOVERY_ONLY'] = '1'
    result = run(cmd, cwd=root, timeout=180, extra_env=env)
    combined = ((result.get('stdout') or '') + '\n' + (result.get('stderr') or '')).strip()
    return {
        'ok': bool(result.get('ok')) and not bool(re.search(r'\bNo tests found\b', combined, re.I)),
        'command': cmd,
        'returncode': result.get('returncode'),
        'stdout': (result.get('stdout') or '')[-12000:],
        'stderr': (result.get('stderr') or '')[-12000:],
        'no_tests_found': bool(re.search(r'\bNo tests found\b', combined, re.I)),
    }


def generate_with_codex(
    framework: str,
    plan: dict[str, Any],
    normalized_testcases: dict[str, Any],
    *,
    allow_foundation_changes: bool = False,
    validate: bool = True,
) -> dict[str, Any]:
    """Architecture-first Codex generation with deterministic rollback gates.

    This is the preferred engine for multi-page RACPAD flows because Codex can use
    the learned analog-spec call graph and Playwright MCP while deterministic gates
    still own file-scope and test-discovery safety.
    """
    root = Path(framework).expanduser().resolve()
    before = _tracked_files(root)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    backup = root / '.aiqa-history' / 'backups' / 'architecture-codex' / stamp
    _copy_baseline(root, list(before), backup)

    prompt = architecture_prompt(plan, normalized_testcases, allow_foundation_changes=allow_foundation_changes)
    prompt += "\n\nEXECUTION MODE\nYou are the primary generator, not merely a reviewer. Use the learned analog specs as executable architecture examples. For multi-page flows preserve page-object transitions/return values instead of collapsing the scenario into one generic screen object. Use Playwright MCP for browser evidence when the AUT is reachable. Modify only the minimum testcase-scoped TypeScript/YAML/feature files needed."
    codex = codex_exec(prompt, cwd=root, sandbox='workspace-write')
    after = _tracked_files(root)
    changed = sorted(rel for rel in set(before) | set(after) if before.get(rel) != after.get(rel))
    created = sorted(rel for rel in changed if rel not in before)
    modified = sorted(rel for rel in changed if rel in before)

    module = str(plan.get('module') or '')
    family = str(plan.get('framework_family') or '')
    architecture_validation = validate_changed_paths(root, changed, module, family)
    foundation_changes = [rel for rel in changed if _foundation_change(rel)]
    if foundation_changes and not allow_foundation_changes:
        architecture_validation.setdefault('violations', []).extend(
            {'file': rel, 'rule': 'framework_foundation_change_without_FRAMEWORK_UPDATE_APPROVED'} for rel in foundation_changes
        )
        architecture_validation['ok'] = False

    specs = [rel for rel in changed if rel.endswith('.spec.ts')]
    discovery = {'ok': None, 'skipped': True, 'reason': 'Validation disabled.'}
    if validate and architecture_validation.get('ok'):
        discovery = _playwright_list(root, specs, module)

    ok = bool(codex.get('ok')) and bool(architecture_validation.get('ok')) and (not validate or discovery.get('ok') is not False)
    rollback = None
    if not ok:
        rollback = _restore(root, before, after, backup)

    result = {
        'ok': ok,
        'engine': 'architecture_codex',
        'framework': str(root),
        'module': module,
        'codex': codex,
        'changed_files': changed,
        'created_files': created,
        'modified_files': modified,
        'architecture_validation': architecture_validation,
        'playwright_discovery': discovery,
        'rollback': rollback,
        'backup_dir': str(backup),
        'message': (
            'Codex generated the testcase-scoped RACPAD changes and deterministic architecture/Playwright gates passed.'
            if ok else
            'Generation was rolled back because Codex execution, architecture policy, or Playwright discovery did not pass.'
        ),
    }
    artifact = ARTIFACTS / 'architecture-codegen' / f"{re.sub(r'[^a-z0-9_-]+','-',str(plan.get('feature') or 'feature').lower())}-{module or 'auto'}-{stamp}.json"
    write_json(artifact, result)
    result['audit_artifact'] = str(artifact)
    return result

from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

import yaml
try:
    import json5
except Exception:  # pragma: no cover
    json5 = None

from .common import ARTIFACTS, write_json

AGENT_ROOT = Path(__file__).resolve().parents[1]
RULES_ROOT = AGENT_ROOT / "rules"
IGNORED_PARTS = {
    "node_modules", ".git", "dist", "build", "coverage", ".next", "reports",
    "playwright-report", "test-results", ".qa-cache", ".aiqa-history", ".codex-backups",
}
SPEC_SUFFIXES = (".spec.ts", ".test.ts", ".spec.tsx", ".test.tsx", ".spec.js", ".test.js")


@dataclass
class LocatorSymbol:
    file: str
    page_class: str
    name: str
    expression: str
    line: int
    tokens: list[str] = field(default_factory=list)


@dataclass
class MethodSymbol:
    file: str
    page_class: str
    name: str
    signature: str
    body_excerpt: str
    line: int
    locator_refs: list[str] = field(default_factory=list)
    tokens: list[str] = field(default_factory=list)


def _read(path: Path, limit: int = 240_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except Exception:
        return ""


def _rel(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except Exception:
        return str(path).replace("\\", "/")


def _safe_files(root: Path, suffixes: tuple[str, ...] | None = None) -> Iterable[Path]:
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        rel_parts = {p.lower() for p in path.relative_to(root).parts}
        if rel_parts.intersection(IGNORED_PARTS):
            continue
        if suffixes and not any(path.name.lower().endswith(s.lower()) for s in suffixes):
            continue
        yield path


def _tokens(*values: str) -> list[str]:
    ignore = {
        "page", "pages", "test", "tests", "spec", "case", "scenario", "flow", "the", "and", "with",
        "button", "field", "click", "enter", "select", "verify", "validate", "expect", "open", "navigate",
        "get", "set", "async", "await", "this", "that", "from", "into", "using", "should", "then", "when",
        "given", "element", "screen", "application", "generated", "new", "existing",
    }
    parts = re.findall(r"[a-z0-9]+", " ".join(str(v or "") for v in values).lower())
    return [p for p in parts if len(p) > 2 and p not in ignore]


def _key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_rules() -> dict[str, Any]:
    return {
        "playwright_core": _load_yaml(RULES_ROOT / "playwright-core.yaml"),
        "racpad": _load_yaml(RULES_ROOT / "profiles" / "racpad.yaml"),
        "human_change_policy": _load_yaml(RULES_ROOT / "human-change-policy.yaml"),
    }


def _strip_json_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"(^|\s)//.*?$", r"\1", text, flags=re.M)
    return text


def _tsconfig_aliases(root: Path) -> dict[str, list[str]]:
    path = root / "tsconfig.json"
    if not path.exists():
        return {}
    raw = _read(path)
    try:
        data = json5.loads(raw) if json5 is not None else json.loads(_strip_json_comments(raw))
        paths = ((data.get("compilerOptions") or {}).get("paths") or {})
        return {str(k): [str(vv) for vv in (v if isinstance(v, list) else [v])] for k, v in paths.items()}
    except Exception:
        # String-aware fallback: extract only quoted path mappings inside the paths block.
        result: dict[str, list[str]] = {}
        start = raw.find('"paths"')
        if start < 0:
            return result
        brace = raw.find('{', start)
        if brace < 0:
            return result
        depth, in_string, escaped, end = 0, False, False, -1
        for i in range(brace, len(raw)):
            ch = raw[i]
            if in_string:
                if escaped: escaped = False
                elif ch == '\\': escaped = True
                elif ch == '"': in_string = False
                continue
            if ch == '"': in_string = True
            elif ch == '{': depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    end = i; break
        if end < 0:
            return result
        block = raw[brace + 1:end]
        for m in re.finditer(r'"([^"]+)"\s*:\s*\[(.*?)\]', block, flags=re.S):
            result[m.group(1)] = re.findall(r'"([^"]+)"', m.group(2))
        return result


def _package_json(root: Path) -> dict[str, Any]:
    try:
        data = json.loads((root / "package.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _playwright_configs(root: Path) -> list[str]:
    names = ["playwright.config.ts", "playwright.config.js", "playwright.config.mts", "playwright.config.mjs", "playwright.config.cjs"]
    return [name for name in names if (root / name).exists()]


def _cucumber_state(root: Path, package: dict[str, Any]) -> dict[str, Any]:
    deps = {**(package.get("dependencies") or {}), **(package.get("devDependencies") or {})}
    configs = [name for name in ("cucumber.js", "cucumber.mjs", "cucumber.cjs", "cucumber.config.js") if (root / name).exists()]
    features = [_rel(p, root) for p in _safe_files(root) if p.suffix.lower() == ".feature"]
    step_dirs = [p for p in (root / "step-definitions", root / "steps", root / "features" / "step-definitions") if p.exists()]
    installed = "@cucumber/cucumber" in deps or "cucumber" in deps
    return {
        "runtime_dependency_present": installed,
        "dependency_version": str(deps.get("@cucumber/cucumber") or deps.get("cucumber") or ""),
        "config_files": configs,
        "feature_file_count": len(features),
        "sample_feature_files": features[:30],
        "step_definition_dirs": [_rel(p, root) for p in step_dirs],
        "ready": bool(installed and (configs or features)),
    }


def _module_dirs(root: Path) -> dict[str, list[str]]:
    roots = {
        "specs": root / "src/test/specs",
        "pages": root / "src/main/pages",
        "fixtures": root / "src/test/resources/fixtures",
        "data_loaders": root / "src/test/resources/data-loader",
        "test_data": root / "src/test/resources/testData",
        "test_suites": root / "src/test/resources/testSuites",
    }
    result: dict[str, list[str]] = {}
    for role, base in roots.items():
        result[role] = sorted([p.name for p in base.iterdir() if p.is_dir()]) if base.exists() else []
    return result


def resolve_module(root: Path, module_hint: str = "", feature: str = "") -> dict[str, Any]:
    dirs = _module_dirs(root)
    candidates = dirs.get("specs") or sorted(set(sum(dirs.values(), [])))
    wanted = _key(module_hint or feature)
    exact = next((m for m in candidates if _key(m) == wanted and wanted), "")
    if exact:
        return {"module": exact, "reason": "exact_normalized_module_match", "candidates": candidates}
    tokens = _tokens(module_hint, feature)
    scored: list[tuple[int, str]] = []
    for module in candidates:
        mk = _key(module)
        score = sum(5 for t in tokens if _key(t) and _key(t) in mk)
        if wanted and wanted in mk:
            score += 10
        if score:
            scored.append((score, module))
    scored.sort(key=lambda x: (-x[0], len(x[1]), x[1].lower()))
    if scored and (len(scored) == 1 or scored[0][0] > scored[1][0]):
        return {"module": scored[0][1], "reason": "semantic_module_match", "candidates": candidates, "scores": scored[:10]}
    return {"module": "", "reason": "ambiguous_or_missing_module", "candidates": candidates, "scores": scored[:10]}


def _class_name(text: str, fallback: str) -> str:
    m = re.search(r"export\s+(?:default\s+)?class\s+([A-Za-z_$][\w$]*)", text)
    return m.group(1) if m else fallback


def _method_symbols(path: Path, root: Path, page_class: str, text: str) -> list[MethodSymbol]:
    results: list[MethodSymbol] = []
    # Handles the dominant RACPAD style: async foo(...) { ... }. This intentionally
    # ignores private utility lambdas and focuses on callable page methods.
    pattern = re.compile(r"(?:^|\n)\s*(?:public\s+|protected\s+|private\s+)?async\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)\s*(?::\s*[^\{\n]+)?\s*\{", re.M)
    for m in pattern.finditer(text):
        start = m.end()
        depth, i = 1, start
        while i < len(text) and depth:
            if text[i] == "{": depth += 1
            elif text[i] == "}": depth -= 1
            i += 1
        body = text[start:i - 1] if depth == 0 else text[start:start + 1800]
        name = m.group(1)
        sig = f"{name}({m.group(2).strip()})"
        loc_refs = sorted(set(re.findall(r"this\.([A-Za-z_$][\w$]*)", body)))[:40]
        line = text[:m.start()].count("\n") + 1
        results.append(MethodSymbol(
            file=_rel(path, root), page_class=page_class, name=name, signature=sig,
            body_excerpt=re.sub(r"\s+", " ", body).strip()[:500], line=line,
            locator_refs=loc_refs, tokens=sorted(set(_tokens(name, body[:1200]))),
        ))
    return results


def _locator_symbols(path: Path, root: Path, page_class: str, text: str) -> list[LocatorSymbol]:
    results: list[LocatorSymbol] = []
    # Captures class fields such as `private readonly saveButton = this.page.getByRole(...)`
    pattern = re.compile(
        r"(?:^|\n)\s*(?:(?:private|protected|public)\s+)?readonly\s+([A-Za-z_$][\w$]*)\s*=\s*(this\.(?:page\.)?(?:locator|getByRole|getByText|getByTestId|getByLabel|getByPlaceholder|buttonByText|buttonByContainsText|linkByText|linkByContainsText|inputByName|labelledControl)[\s\S]{0,700}?);",
        re.M,
    )
    for m in pattern.finditer(text):
        name = m.group(1)
        expr = re.sub(r"\s+", " ", m.group(2)).strip()
        line = text[:m.start()].count("\n") + 1
        results.append(LocatorSymbol(
            file=_rel(path, root), page_class=page_class, name=name, expression=expr[:700], line=line,
            tokens=sorted(set(_tokens(name, expr))),
        ))
    # RACPAD also has const XPATHs outside the class; index those as selector evidence.
    for m in re.finditer(r"(?:^|\n)\s*const\s+([A-Z][A-Z0-9_]*)\s*=\s*([^;\n]+);", text):
        if not re.search(r"xpath|selector|testid|data-|//", m.group(0), flags=re.I):
            continue
        name = m.group(1)
        expr = re.sub(r"\s+", " ", m.group(2)).strip()
        line = text[:m.start()].count("\n") + 1
        results.append(LocatorSymbol(
            file=_rel(path, root), page_class=page_class, name=name, expression=expr[:700], line=line,
            tokens=sorted(set(_tokens(name, expr))),
        ))
    return results


def build_reuse_index(root: Path, module: str = "") -> dict[str, Any]:
    page_root = root / "src/main/pages"
    roots: list[Path] = []
    if module and (page_root / module).exists():
        roots.append(page_root / module)
    if (page_root / "shared").exists():
        roots.append(page_root / "shared")
    if not roots and page_root.exists():
        roots.append(page_root)
    pages: list[dict[str, Any]] = []
    methods: list[MethodSymbol] = []
    locators: list[LocatorSymbol] = []
    for base in roots:
        for path in sorted(base.rglob("*.ts")):
            if path.name.endswith(".d.ts"):
                continue
            text = _read(path)
            if "class " not in text:
                continue
            cls = _class_name(text, path.stem)
            ms = _method_symbols(path, root, cls, text)
            ls = _locator_symbols(path, root, cls, text)
            methods.extend(ms); locators.extend(ls)
            pages.append({
                "file": _rel(path, root), "class": cls,
                "extends_base_page": bool(re.search(r"extends\s+BasePage\b", text)),
                "method_count": len(ms), "locator_count": len(ls),
                "imports": re.findall(r"from\s+['\"]([^'\"]+)['\"]", text)[:80],
            })
    return {
        "module": module,
        "page_files": pages,
        "method_count": len(methods),
        "locator_count": len(locators),
        "methods": [asdict(x) for x in methods],
        "locators": [asdict(x) for x in locators],
    }


def _spec_style(root: Path, module: str) -> dict[str, Any]:
    spec_root = root / "src/test/specs" / module if module else root / "src/test/specs"
    files = sorted(spec_root.glob("*.spec.ts")) if spec_root.exists() else []
    fixture_imports: Counter[str] = Counter()
    test_apis: Counter[str] = Counter()
    aliases: Counter[str] = Counter()
    sample_imports: list[dict[str, Any]] = []
    for path in files[:200]:
        text = _read(path, 80_000)
        imports = re.findall(r"import\s+([\s\S]*?)\s+from\s+['\"]([^'\"]+)['\"]\s*;", text)
        for clause, source in imports:
            if source.startswith("@"): aliases[source.split("/")[0] + ("/*" if "/" in source else "")] += 1
            if "fixtures" in source or source == "@playwright/test":
                fixture_imports[source] += 1
                if "testDetails" in clause: test_apis["testDetails"] += 1
                elif re.search(r"\btest\b", clause): test_apis["test"] += 1
        if len(sample_imports) < 20:
            sample_imports.append({"file": _rel(path, root), "imports": [s for _, s in imports[:20]]})
    dominant_fixture = fixture_imports.most_common(1)[0][0] if fixture_imports else ""
    dominant_api = test_apis.most_common(1)[0][0] if test_apis else ""
    return {
        "spec_count": len(files),
        "dominant_fixture_import": dominant_fixture,
        "fixture_import_counts": dict(fixture_imports),
        "dominant_test_api": dominant_api,
        "test_api_counts": dict(test_apis),
        "alias_usage_counts": dict(aliases),
        "sample_imports": sample_imports,
    }


def _spec_reuse_index(root: Path, module: str) -> list[dict[str, Any]]:
    spec_root = root / "src/test/specs" / module if module else root / "src/test/specs"
    results: list[dict[str, Any]] = []
    if not spec_root.exists():
        return results
    # Learn page-class return transitions so chained RACPAD flows can be reconstructed
    # from existing specs, e.g. HomePage.clickInventoryTab() -> InventoryMultiListGridPage.
    class_to_file: dict[str, str] = {}
    returns: dict[tuple[str, str], str] = {}
    for page in _safe_files(root / "src/main/pages", (".ts",)) if (root / "src/main/pages").exists() else []:
        text = _read(page, 160_000)
        cls = _class_name(text, page.stem)
        class_to_file[cls] = _rel(page, root)
        for m in re.finditer(r"(?:public\s+|protected\s+|private\s+)?async\s+([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*:\s*Promise<\s*([A-Za-z_$][\w$]*)\s*>", text):
            returns[(cls, m.group(1))] = m.group(2)
    for path in sorted(spec_root.rglob("*.spec.ts")):
        text = _read(path, 180_000)
        imports = {}
        for clause, source in re.findall(r"import\s+([\s\S]*?)\s+from\s+['\"]([^'\"]+)['\"]\s*;", text):
            # Include aliased imports: `MicrosoftLoginPage as LoginPage`.
            for orig, alias in re.findall(r"\b([A-Z][A-Za-z0-9_$]*)\s+as\s+([A-Z][A-Za-z0-9_$]*)\b", clause):
                imports[alias] = source
            stripped = re.sub(r"\b[A-Z][A-Za-z0-9_$]*\s+as\s+[A-Z][A-Za-z0-9_$]*\b", "", clause)
            for name in re.findall(r"\b([A-Z][A-Za-z0-9_$]*)\b", stripped):
                imports[name] = source
        variables: dict[str, dict[str, str]] = {}
        for var, cls in re.findall(r"\bconst\s+([A-Za-z_$][\w$]*)\s*=\s*new\s+([A-Z][A-Za-z0-9_$]*)\s*\(", text):
            variables[var] = {"class": cls, "import": imports.get(cls, "") or class_to_file.get(cls, "")}
        calls: list[dict[str, Any]] = []
        pattern = re.compile(r"(?:(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*)?await\s+([A-Za-z_$][\w$]*)\.([A-Za-z_$][\w$]*)\s*\(")
        for m in pattern.finditer(text):
            assigned, var, method = m.group(1), m.group(2), m.group(3)
            owner = variables.get(var) or {}
            if not owner:
                continue
            calls.append({
                "receiver": var, "page_class": owner.get("class", ""), "page_import": owner.get("import", ""),
                "method": method, "assigned_to": assigned or "", "line": text[:m.start()].count("\n") + 1,
            })
            if assigned:
                return_class = returns.get((str(owner.get("class") or ""), method), "")
                if return_class:
                    variables[assigned] = {"class": return_class, "import": imports.get(return_class, "") or class_to_file.get(return_class, "")}
        titles = re.findall(r"(?:title|testCaseId|featureName)\s*:\s*['\"]([^'\"]+)['\"]", text)
        results.append({
            "file": _rel(path, root), "imports": imports, "variables": variables, "calls": calls,
            "titles": titles[:30], "tokens": sorted(set(_tokens(path.stem, " ".join(titles), " ".join(c["method"] for c in calls)))),
        })
    return results

def _rank_analog_specs(specs: list[dict[str, Any]], scenario: dict[str, Any], feature: str) -> list[dict[str, Any]]:
    scenario_text = " ".join([feature, str(scenario.get("title") or ""), str(scenario.get("page") or "")] + [str(x.get("target") or x.get("description") or "") for x in scenario.get("steps") or []])
    st = set(_tokens(scenario_text))
    title_tokens = set(_tokens(str(scenario.get("title") or "")))
    out=[]
    for spec in specs:
        tokens=set(spec.get("tokens") or [])
        file_tokens=set(_tokens(Path(spec.get("file", "")).stem))
        spec_title_tokens=set(_tokens(" ".join(spec.get("titles") or [])))
        overlap=len(st & tokens)
        title_overlap=len(title_tokens & (file_tokens | spec_title_tokens))
        ratio=SequenceMatcher(None, _key(str(scenario.get("title") or "")), _key(" ".join(spec.get("titles") or []) + " " + Path(spec.get("file", "")).stem)).ratio()
        file_ratio=SequenceMatcher(None, _key(str(scenario.get("title") or "")), _key(Path(spec.get("file", "")).stem)).ratio()
        call_count=len(spec.get("calls") or [])
        extra_file_tokens=len(file_tokens - title_tokens - {feature.lower()})
        score=overlap*6 + title_overlap*16 + int(ratio*25) + int(file_ratio*55) - extra_file_tokens*14 - min(35, max(0, call_count-8))
        out.append({"score":score, **spec})
    return sorted(out,key=lambda x:(-x["score"],x.get("file","")))

def _duplicate_ts_js(root: Path) -> list[str]:
    twins: list[str] = []
    for ts in _safe_files(root, (".ts",)):
        if ts.name.endswith(".d.ts"):
            continue
        js = ts.with_suffix(".js")
        if js.exists():
            twins.append(_rel(ts, root))
    return sorted(twins)


def _detect_racpad(root: Path, aliases: dict[str, list[str]]) -> bool:
    required = [
        root / "src/main/pages", root / "src/test/specs", root / "src/test/resources/fixtures",
        root / "src/test/resources/testData", root / "src/main/config/environment.ts",
    ]
    alias_keys = set(aliases)
    return all(p.exists() for p in required) and {"@pages/*", "@fixtures/*", "@testData/*", "@config/*"}.issubset(alias_keys)


def analyze_framework(framework_path: str | Path, module_hint: str = "", feature: str = "", *, persist: bool = False) -> dict[str, Any]:
    root = Path(framework_path).expanduser().resolve()
    if not root.exists():
        return {"ok": False, "error": f"Framework path does not exist: {root}"}
    aliases = _tsconfig_aliases(root)
    package = _package_json(root)
    module_resolution = resolve_module(root, module_hint, feature)
    module = str(module_resolution.get("module") or "")
    module_dirs = _module_dirs(root)
    racpad = _detect_racpad(root, aliases)
    family = "racpad_enterprise_playwright" if racpad else "cucumber_playwright" if _cucumber_state(root, package).get("ready") else "playwright_typescript"
    reuse = build_reuse_index(root, module)
    style = _spec_style(root, module)
    spec_reuse_index = _spec_reuse_index(root, module)
    configs = _playwright_configs(root)
    config_text = "\n".join(_read(root / c, 200_000) for c in configs)
    dynamic_child_projects = bool(re.search(r"readdirSync\s*\(", config_text) and re.search(r"projects\s*:", config_text) and re.search(r"testDir\s*:\s*path\.(?:join|resolve)", config_text))
    profile = {
        "ok": True,
        "schema_version": "astraheal.framework-understanding/v2",
        "framework_path": str(root),
        "family": family,
        "racpad_signature": racpad,
        "module_resolution": module_resolution,
        "module": module,
        "module_directories": module_dirs,
        "playwright_configs": configs,
        "dynamic_child_projects": dynamic_child_projects,
        "expected_spec_root": f"src/test/specs/{module}" if module else "src/test/specs/<module>",
        "expected_page_root": f"src/main/pages/{module}" if module else "src/main/pages/<module>",
        "shared_page_root": "src/main/pages/shared" if (root / "src/main/pages/shared").exists() else "",
        "fixture_root": f"src/test/resources/fixtures/{module}" if module else "src/test/resources/fixtures/<module>",
        "data_loader_root": f"src/test/resources/data-loader/{module}" if module else "src/test/resources/data-loader/<module>",
        "test_data_root": f"src/test/resources/testData/{module}" if module else "src/test/resources/testData/<module>",
        "test_suite_root": f"src/test/resources/testSuites/{module}" if module else "src/test/resources/testSuites/<module>",
        "tsconfig_aliases": aliases,
        "spec_style": style,
        "reuse_index": reuse,
        "spec_reuse_index": spec_reuse_index,
        "cucumber": _cucumber_state(root, package),
        "typescript_javascript_twins": _duplicate_ts_js(root),
        "typescript_javascript_twin_count": len(_duplicate_ts_js(root)),
        "package": {
            "name": package.get("name"), "version": package.get("version"),
            "scripts": package.get("scripts") or {},
            "playwright_version": ((package.get("devDependencies") or {}).get("@playwright/test") or (package.get("dependencies") or {}).get("@playwright/test") or ""),
            "node_engine": ((package.get("engines") or {}).get("node") or ""),
        },
        "rules": load_rules(),
    }
    profile["standards_advice"] = standards_advice(profile)
    if persist:
        safe_name = _key(root.name) or "framework"
        out = ARTIFACTS / "framework-profiles" / f"{safe_name}-{module or 'auto'}.json"
        write_json(out, profile)
        profile["profile_artifact"] = str(out)
    return profile


def standards_advice(profile: dict[str, Any]) -> dict[str, Any]:
    if not profile.get("ok"):
        return {"ok": False, "recommendations": []}
    recs: list[dict[str, Any]] = []
    twins = profile.get("typescript_javascript_twins") or []
    if twins:
        recs.append({
            "severity": "high", "id": "stale-js-beside-ts", "auto_apply": False,
            "title": "Remove or isolate emitted JavaScript beside TypeScript source after human review",
            "reason": "Same-stem .js/.ts files can let Node or tooling resolve stale JavaScript that no longer matches TypeScript aliases/imports.",
            "examples": twins[:20],
            "suggested_change": "Use TypeScript directly for Playwright, set noEmit for test typechecking or emit to a dedicated outDir, and remove stale src/**/*.js only after confirming they are generated artifacts.",
        })
    configs = profile.get("playwright_configs") or []
    if "playwright.config.ts" in configs and "playwright.config.js" in configs:
        recs.append({
            "severity": "high", "id": "duplicate-playwright-config", "auto_apply": False,
            "title": "Keep one authoritative Playwright config or invoke an explicit config",
            "reason": "Parallel JS and TS Playwright configs create ambiguity and can preserve stale path/config behavior.",
            "suggested_change": "Prefer playwright.config.ts; archive/remove the emitted JS copy after approval, or make scripts pass --config explicitly.",
        })
    cucumber = profile.get("cucumber") or {}
    if not cucumber.get("runtime_dependency_present"):
        recs.append({
            "severity": "info", "id": "cucumber-not-installed", "auto_apply": False,
            "title": "BDD/Cucumber is not currently a native runtime in this repository",
            "reason": "No @cucumber/cucumber dependency, Cucumber config, or .feature files were detected.",
            "suggested_change": "If native Gherkin execution is required, generate a proposal for CucumberJS dependency/config/features/step-definitions. Do not change package/config files without FRAMEWORK_UPDATE_APPROVED.",
        })
    if profile.get("racpad_signature"):
        env_path = Path(profile.get("framework_path") or "") / "src/main/config/environment.ts"
        env_text = _read(env_path, 120_000) if env_path.exists() else ""
        if re.search(r"password[^\n]{0,160}\|\|\s*['\"][^'\"]+['\"]", env_text, re.I) or re.search(r"resolvePin[\s\S]{0,400}\|\|\s*['\"][0-9]+['\"]", env_text):
            recs.append({
                "severity": "high", "id": "credential-defaults-in-environment-resolver", "auto_apply": False,
                "title": "Remove credential/PIN fallback literals from environment resolution after security review",
                "reason": "Authentication secrets and PIN-like values should be supplied by secret management/environment rather than source-code defaults.",
                "suggested_change": "Make missing secure inputs fail explicitly and source values from the existing runtime secret mechanism. Apply only as a reviewed framework-foundation change.",
            })
    aliases = profile.get("tsconfig_aliases") or {}
    if profile.get("racpad_signature") and "@base/*" not in aliases:
        recs.append({"severity": "medium", "id": "missing-base-alias", "auto_apply": False, "title": "Review BasePage alias consistency", "reason": "RACPAD-style page classes normally share a stable @base/* contract.", "suggested_change": "Align tsconfig aliases and imports only after checking all existing page classes."})
    recs.append({
        "severity": "policy", "id": "framework-foundation-gate", "auto_apply": False,
        "title": "Treat package/config/BasePage/fixture/reporters as proposal-only changes",
        "reason": "These files affect every suite and should not be silently modified during testcase generation.",
        "approval_token": "FRAMEWORK_UPDATE_APPROVED",
    })
    return {"ok": True, "recommendations": recs}


def _score_symbol(symbol: dict[str, Any], tokens: list[str], action: str = "", target: str = "") -> int:
    st = set(symbol.get("tokens") or _tokens(symbol.get("name", ""), symbol.get("body_excerpt", ""), symbol.get("expression", "")))
    score = sum(4 for t in tokens if t in st)
    name = str(symbol.get("name") or "")
    nk = _key(name)
    tk = _key(re.sub(r"^(click|fill|enter|type|select|choose|verify|validate|assert|open|navigate|go to)\s+", "", target.strip(), flags=re.I))
    action_key = _key(action)
    desired = action_key + tk
    if tk and nk == desired:
        score += 120
    elif tk and (nk.endswith(tk) or tk in nk):
        score += 55
    if action and nk.startswith(action_key):
        score += 12
    synonyms = {
        "click": ("click", "open", "select", "choose"), "fill": ("fill", "enter", "type", "set"),
        "enter": ("fill", "enter", "type", "set"), "verify": ("verify", "expect", "is", "has", "get", "wait"),
        "assert": ("verify", "expect", "is", "has", "get", "wait"), "navigate": ("goto", "open", "navigate"), "open": ("goto", "open", "navigate"),
    }
    if any(nk.startswith(s) for s in synonyms.get(action.lower(), ())):
        score += 8
    # Penalize generic dropdown/list methods unless the target actually mentions them.
    if any(x in nk for x in ("dropdown", "list", "grid")) and not any(x in _key(target) for x in ("dropdown", "list", "grid")):
        score -= 18
    return score


def build_generation_plan(framework_path: str | Path, feature: str, scenarios: list[dict[str, Any]], module_hint: str = "") -> dict[str, Any]:
    profile = analyze_framework(framework_path, module_hint=module_hint, feature=feature, persist=True)
    if not profile.get("ok"):
        return profile
    root = Path(profile["framework_path"])
    module = str(profile.get("module") or "")
    if profile.get("racpad_signature") and not module:
        return {
            "ok": False, "needs_user_input": True, "framework_profile": profile,
            "message": "RACPAD architecture was detected, but the module is ambiguous. Pass --module-name using an existing src/test/specs child folder.",
        }
    reuse = profile.get("reuse_index") or {}
    methods = reuse.get("methods") or []
    locators = reuse.get("locators") or []
    spec_blueprints = profile.get("spec_reuse_index") or []
    scenario_plans: list[dict[str, Any]] = []
    all_page_files = [p.get("file") for p in reuse.get("page_files") or [] if p.get("file")]
    for scenario in scenarios:
        steps_out: list[dict[str, Any]] = []
        scenario_tokens = _tokens(feature, scenario.get("title", ""), scenario.get("page", ""))
        page_scores: Counter[str] = Counter()
        analogs = _rank_analog_specs(spec_blueprints, scenario, feature)
        for step in scenario.get("steps") or []:
            action = str(step.get("action") or "perform").lower()
            target = str(step.get("target") or step.get("description") or "")
            tokens = sorted(set(scenario_tokens + _tokens(target, step.get("description", ""))))
            ranked_methods = sorted(
                ({"score": _score_symbol(m, tokens, action, target), **m} for m in methods),
                key=lambda x: (-x["score"], x.get("file", ""), x.get("line", 0)),
            )
            ranked_locators = sorted(
                ({"score": _score_symbol(l, tokens, action, target), **l} for l in locators),
                key=lambda x: (-x["score"], x.get("file", ""), x.get("line", 0)),
            )
            best_method = ranked_methods[0] if ranked_methods and ranked_methods[0]["score"] >= 8 else None
            best_locator = ranked_locators[0] if ranked_locators and ranked_locators[0]["score"] >= 8 else None
            if best_method: page_scores[best_method["file"]] += best_method["score"]
            if best_locator: page_scores[best_locator["file"]] += max(1, best_locator["score"] // 2)
            steps_out.append({
                "step_index": len(steps_out) + 1,
                "action": action,
                "target": target,
                "reuse_method": best_method,
                "reuse_locator": best_locator,
                "top_method_candidates": ranked_methods[:5],
                "top_locator_candidates": ranked_locators[:5],
                "recommended_page_file": (best_method or best_locator or {}).get("file", ""),
                "decision": "reuse_method" if best_method else "reuse_locator_and_add_method" if best_locator else "browser_ground_then_add_locator_and_method",
            })
        recommended_page = page_scores.most_common(1)[0][0] if page_scores else ""
        if not recommended_page and all_page_files:
            # keep empty if there are multiple semantically unrelated pages; generation
            # should then use Codex/MCP evidence rather than arbitrary first-file selection.
            if len(all_page_files) == 1:
                recommended_page = all_page_files[0]
        distinct_pages = sorted(set(str(x.get("recommended_page_file") or "") for x in steps_out if x.get("recommended_page_file")))
        # Credentials are usually handled by one composite shared login method. Surface that
        # reusable pattern rather than recommending separate username/password field methods.
        login_method = next((m for m in methods if m.get("name") == "login" and "microsoft-login" in str(m.get("file") or "")), None)
        credential_steps = [x["step_index"] for x in steps_out if re.search(r"username|user name|password|credential", str(x.get("target") or ""), re.I)]
        composite_reuse=[]
        if login_method and len(credential_steps) >= 2:
            composite_reuse.append({"covers_steps": credential_steps, "method": login_method, "argument_source": "resolveCredentials(testData)", "decision": "reuse_composite_login_method"})
        scenario_plans.append({
            "scenario_id": scenario.get("id"), "title": scenario.get("title"),
            "recommended_page_file": recommended_page if len(distinct_pages) <= 1 else "",
            "multi_page_flow": len(distinct_pages) > 1,
            "page_files_in_step_plan": distinct_pages,
            "composite_reuse": composite_reuse,
            "analog_spec_candidates": analogs[:5],
            "best_analog_spec": analogs[0] if analogs and analogs[0].get("score",0) >= 12 else {},
            "steps": steps_out,
        })
    plan = {
        "ok": True,
        "schema_version": "astraheal.codegen-plan/v2",
        "framework_path": str(root), "feature": feature, "module": module,
        "framework_family": profile.get("family"),
        "spec_directory": profile.get("expected_spec_root"),
        "page_directory": profile.get("expected_page_root"),
        "fixture_import": (profile.get("spec_style") or {}).get("dominant_fixture_import"),
        "test_api": (profile.get("spec_style") or {}).get("dominant_test_api"),
        "scenario_plans": scenario_plans,
        "contains_multi_page_flow": any(bool(x.get("multi_page_flow")) for x in scenario_plans),
        "rules_applied": ["rules/playwright-core.yaml"] + (["rules/profiles/racpad.yaml"] if profile.get("racpad_signature") else []),
        "framework_profile_artifact": profile.get("profile_artifact", ""),
        "foundation_change_policy": "proposal_only_without_FRAMEWORK_UPDATE_APPROVED",
        "bdd_runtime": profile.get("cucumber"),
    }
    safe_name = _key(feature) or "feature"
    out = ARTIFACTS / "generation-plans" / f"{safe_name}-{module or 'auto'}.json"
    write_json(out, plan)
    plan["plan_artifact"] = str(out)
    return plan


def architecture_prompt(plan: dict[str, Any], normalized_testcases: dict[str, Any], *, allow_foundation_changes: bool = False) -> str:
    rules = load_rules()
    approval = "FRAMEWORK_UPDATE_APPROVED" if allow_foundation_changes else "NOT APPROVED"
    return f"""
You are the AstraHeal architecture-aware Playwright TypeScript Code Generation Agent running through Codex CLI.

TARGET FRAMEWORK
{json.dumps({k: plan.get(k) for k in ('framework_path','framework_family','module','spec_directory','page_directory','fixture_import','test_api','bdd_runtime')}, indent=2)}

HARD RULES (enforced again after your work)
1. Learn and preserve the target repository architecture. Do not convert it into a generic Playwright layout.
2. For RACPAD, every new executable spec must be under src/test/specs/{plan.get('module') or '<module>'}/ and must be TypeScript.
3. Reuse existing page classes, locators and methods before creating anything. Search src/main/pages/{plan.get('module') or '<module>'}/ recursively and src/main/pages/shared/.
4. RACPAD owns locators and reusable actions inside the page classes. Do NOT create a new generic pageObjects/ or pages/ hierarchy.
5. If the exact locator exists, reuse it. If a related locator exists, reuse it when semantically correct. Only create a locator after Playwright MCP / Playwright Codegen / DOM evidence proves the selector.
6. If the function/method already exists, call it from the spec. If not, add the smallest reusable method to the correct existing page class. Create a new page class only when no existing page owns that application surface.
7. Preserve the module's existing fixture/test API and tsconfig aliases. Prefer {plan.get('fixture_import') or 'the dominant module fixture'} and {plan.get('test_api') or 'the dominant test API'} when compatible with the scenario.
8. Reuse @config/environment and existing credential/data loaders. Never hardcode credentials, PINs, URLs, or secrets into generated source.
9. Do not use page.locator/getByRole/etc directly in a spec when a page layer exists. Do not add waitForTimeout. Prefer locator auto-waiting and existing BasePage helpers.
10. Never modify a .js file when a same-stem .ts file exists. Never modify node_modules, reports, caches, backups, or generated execution artifacts.
11. package.json, package-lock.json, playwright.config.*, tsconfig.json, BasePage, module test-fixture, reporters, global setup and Cucumber runtime files are FOUNDATION files. Current approval: {approval}. If approval is NOT APPROVED, do not edit them; write a proposal in .astraheal/proposals/ instead.
12. The attached RACPAD repository does not currently have native Cucumber runtime. If BDD is requested, preserve Gherkin semantics, but propose runtime/config changes unless Cucumber is already installed.
13. Preserve testcase step order. Keep specs thin; reusable behavior belongs in pages/fixtures/helpers according to existing conventions.
14. After changes run the narrowest safe validation: TypeScript/noEmit if available and npx playwright test --list for the generated spec/project. Fix only generation-related compile/discovery issues.
15. If the framework itself prevents standards-compliant generation, do not silently refactor it. Produce a human proposal explaining the exact file, reason, minimal change and validation command.

REUSE / PLACEMENT PLAN
{json.dumps(plan, indent=2)[:50000]}

NORMALIZED TESTCASES
{json.dumps(normalized_testcases, indent=2)[:50000]}

CORE RULE FILE SUMMARY
{json.dumps(rules, indent=2)[:30000]}

Return work only inside the target repository. At the end, print a concise JSON object with changed_files, reused_symbols, created_symbols, proposals, validations, and unresolved_browser_grounding.
""".strip()


def validate_changed_paths(framework_path: str | Path, changed_files: list[str], module: str, family: str = "") -> dict[str, Any]:
    root = Path(framework_path).expanduser().resolve()
    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    module_key = module or ""
    for rel in sorted(set(str(x).replace("\\", "/").lstrip("./") for x in changed_files if x)):
        p = root / rel
        if any(part.lower() in IGNORED_PARTS or part.lower() == "node_modules" for part in Path(rel).parts):
            violations.append({"file": rel, "rule": "forbidden_generated_or_dependency_path"})
        if rel.endswith(".js") and p.with_suffix(".ts").exists():
            violations.append({"file": rel, "rule": "never_modify_js_when_ts_twin_exists"})
        if family == "racpad_enterprise_playwright" and rel.endswith(".spec.ts"):
            expected = f"src/test/specs/{module_key}/"
            if module_key and not rel.startswith(expected):
                violations.append({"file": rel, "rule": "racpad_spec_outside_module_project", "expected_prefix": expected})
            if p.exists():
                text = _read(p, 200_000)
                fixture_prefix = f"@fixtures/{module_key}/" if module_key else "@fixtures/"
                if fixture_prefix not in text:
                    violations.append({"file": rel, "rule": "racpad_generated_spec_must_reuse_module_fixture", "expected_import_prefix": fixture_prefix})
                if re.search(r"\bpage\.(?:locator|getByRole|getByText|getByTestId|getByLabel|getByPlaceholder|getByAltText|getByTitle)\s*\(", text):
                    violations.append({"file": rel, "rule": "racpad_raw_locator_in_spec_forbidden"})
                if "waitForTimeout(" in text:
                    violations.append({"file": rel, "rule": "hard_wait_forbidden"})
        if family == "racpad_enterprise_playwright" and rel.startswith("src/main/pages/") and p.exists():
            text = _read(p, 240_000)
            if "waitForTimeout(" in text:
                violations.append({"file": rel, "rule": "hard_wait_forbidden"})
            if rel.startswith("src/main/pages/shared/"):
                warnings.append({"file": rel, "rule": "shared_page_change_requires_human_review"})
        if rel in {"package.json", "package-lock.json", "playwright.config.ts", "playwright.config.js", "tsconfig.json", "cucumber.js", "cucumber.mjs"}:
            warnings.append({"file": rel, "rule": "framework_foundation_change_requires_human_approval"})
    return {"ok": not violations, "violations": violations, "warnings": warnings}

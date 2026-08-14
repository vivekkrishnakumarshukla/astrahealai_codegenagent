# AstraHeal Code Generation Agent v1.1.0

CLI-only, architecture-aware Playwright TypeScript generation from XLS/XLSX/CSV/MD/TXT/DOC/DOCX/PDF/Gherkin sources. v1.1.0 adds a strict enterprise framework-learning layer designed for complex repositories such as RACPAD rather than treating every Playwright repo as `tests/ + pages/`.

## What changed in v1.1.0

- Detects RACPAD architecture from real paths **and** TypeScript aliases.
- Resolves the target module under `src/test/specs/<module>`.
- Indexes reusable page classes, locators and methods under `src/main/pages/<module>` and `src/main/pages/shared`.
- Learns module fixture style, including `@fixtures/<module>/test-fixture` and `testDetails.each(...)`.
- Learns existing YAML/data-loader layout under `src/test/resources`.
- Indexes existing executable specs as reusable orchestration blueprints and reconstructs returned page-object transitions.
- Detects multi-page flows. These use the architecture-first Codex engine instead of the legacy one-screen generator.
- Creates RACPAD-native YAML for testcase-scoped data in compatibility-safe single-page cases and never writes new credentials into it.
- Adds deterministic architecture guards for spec location, fixture reuse, raw locator leakage, hard waits and `.js` writes beside authoritative `.ts`.
- Detects missing Cucumber runtime and produces a human proposal instead of silently changing package/config files.
- Detects framework-standard risks such as `.ts/.js` twins, duplicate Playwright configs and source-code credential/PIN defaults without auto-changing foundation files.

## Rule and constraint locations

The rules are deliberately split so model prompts are not the only control:

- `rules/playwright-core.yaml` — universal Playwright generation/reuse/security/validation policy.
- `rules/profiles/racpad.yaml` — RACPAD-specific folder ownership, fixture, YAML, module and BDD rules.
- `rules/human-change-policy.yaml` — what may be changed automatically, what needs approval, and what must never be touched.
- `AGENTS.md` — Codex instruction hierarchy and RACPAD operating contract.
- `astra_cli/framework_architecture.py` — deterministic framework detection, alias parsing, reuse index, analog-spec call graph, generation plan and standards adviser.
- `astra_cli/architecture_codegen.py` — architecture-first Codex execution, change snapshotting, policy validation, Playwright discovery and rollback.
- `qa_pipeline/modules/playwright_ts_generator/enterprise_add_new_tests.py` — preserved AstraHeal generation engine with RACPAD-aware placement/data/spec guards for compatible single-page flows.

Runtime learned evidence is written to `artifacts/framework-profiles/` and `artifacts/generation-plans/`.

## Recommended RACPAD workflow

```bash
./scripts/setup.sh
./scripts/configure_codex_mcp.sh
codex login

# 1. Prove what the agent learned before changing code.
./scripts/run.sh framework-profile \
  --framework /path/to/qa_racpad_ts_automation \
  --module-name inventory \
  --feature inventory

# 2. Ask for framework improvement recommendations. This command does not modify foundation files.
./scripts/run.sh standards-check \
  --framework /path/to/qa_racpad_ts_automation \
  --module-name inventory

# 3. Preview reuse/page-transition decisions from the testcase source.
./scripts/run.sh plan-generation \
  --source /path/to/functional_testcases.xlsx \
  --feature inventory \
  --module-name inventory \
  --framework /path/to/qa_racpad_ts_automation

# 4. Generate. Auto mode prefers architecture-Codex for RACPAD when Codex is available.
./scripts/run.sh generate \
  --source /path/to/functional_testcases.xlsx \
  --feature inventory \
  --module-name inventory \
  --framework /path/to/qa_racpad_ts_automation \
  --architecture-mode strict \
  --generation-engine auto
```

On Windows use the equivalent `scripts\\run.cmd` or `scripts\\run.ps1` wrappers.

## How reuse works

For each testcase the agent builds a plan before writing files. It first looks for a similar existing module spec, then maps its page-object transition graph. It also ranks exact reusable methods/locators in the module and shared pages. Composite methods such as `login(credentials)` are preferred over regenerating username/password field actions. Only genuinely missing UI behavior is eligible for browser grounding and a new locator/method.

For RACPAD, a new spec is constrained to:

```text
src/test/specs/<module>/<generated-name>.spec.ts
```

Existing or new reusable UI code belongs to the owning page class under:

```text
src/main/pages/<module>/...
src/main/pages/shared/...   # reuse first; creating new shared framework behavior is gated
```

Testcase-scoped generated data belongs under the module test-data root. Framework foundation changes are not mixed into testcase generation.

## Playwright MCP and Codegen

`configure-mcp` configures the Playwright MCP server for Codex. The existing `codegen-start`, `codegen-status` and `codegen-stop` commands remain available for explicit Playwright Codegen capture. Architecture rules require proven browser evidence before introducing brittle selectors.

## BDD / Cucumber

The agent can normalize Gherkin/BDD inputs. If the target framework already has CucumberJS, generation must follow that runtime. If it does not—as in the analyzed RACPAD baseline—the agent creates a proposal under `.astraheal/proposals/` instead of silently introducing Cucumber dependencies/configuration.

## Foundation update approval

Use the exact token only after reviewing a proposal:

```bash
--approve-framework-updates FRAMEWORK_UPDATE_APPROVED
```

This gate exists for `package.json`, Playwright/TypeScript/Cucumber configs, BasePage, fixtures, reporters and similar shared framework files. Testcase generation should normally not require it.

## Safety behavior

If a RACPAD testcase is detected as a multi-page flow and Codex CLI is unavailable, strict generation **stops safely** rather than using the old one-screen placement logic. Install/authenticate Codex and rerun, or inspect the generated plan first. Architecture-Codex snapshots relevant files before modification and rolls changes back when architecture policy or Playwright test discovery fails.

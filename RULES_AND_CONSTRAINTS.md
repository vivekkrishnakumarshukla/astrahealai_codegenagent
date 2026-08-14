# Where Playwright Generation Rules and Constraints Are Defined

The generator intentionally does not keep all architecture decisions in one prompt. Rules are split into declarative policies, Codex instructions and deterministic enforcement.

## 1. `rules/playwright-core.yaml`

Framework-independent Playwright rules. This is the first place to change universal behavior such as:

- learn before generate
- reuse before create
- page-object separation
- locator preference
- no hardcoded credentials
- no hard waits
- browser evidence for new locators
- validation and rollback requirements

## 2. `rules/profiles/racpad.yaml`

RACPAD-specific architecture contract. This is the principal file for RACPAD placement and reuse rules. It defines:

- `src/test/specs/{module}` as the spec destination
- module/shared page directories
- fixture/data-loader/test-data/test-suite roots
- locator and method ownership by page class
- TypeScript-only source preference
- custom fixture preservation
- module-specific `test` / `testDetails` behavior
- analog-spec learning
- page-object transition preservation
- multi-page strict-mode behavior
- BDD/Cucumber proposal behavior
- RACPAD quality gates

If RACPAD evolves to a new directory or fixture convention, update this profile rather than hardcoding another prompt.

## 3. `rules/human-change-policy.yaml`

Defines which changes can be automatic and which require human approval.

Typical testcase-scoped files can be written when architecture allows them, while package/config/BasePage/fixture/reporter/global setup files are proposal-only. The approval token is `FRAMEWORK_UPDATE_APPROVED`.

## 4. `AGENTS.md`

This is the Codex-facing instruction contract. It tells Codex how to interpret the declarative policies and how to behave while editing a target repository. It includes the RACPAD hard constraints, reuse order, browser-grounding requirements, BDD policy, foundation-file approval gate and rollback expectations.

## 5. `astra_cli/framework_architecture.py`

This is deterministic enforcement and framework-learning logic. It:

- parses repository layout and `tsconfig` aliases
- detects RACPAD architecture
- resolves the target module
- profiles fixture/test style
- indexes page classes, methods and locators
- indexes existing specs as workflow examples
- reconstructs page transitions
- ranks analog specs
- builds the per-step generation plan
- detects standards issues
- rejects invalid changed paths/content

Important rules are therefore checked in code after AI generation, not trusted solely to a prompt.

## 6. `astra_cli/architecture_codegen.py`

This is the safe Codex write engine. It:

- snapshots the target repository scope
- invokes Codex with the learned architecture plan
- captures file changes
- checks every changed file against the architecture/human-change policy
- validates Playwright discovery when available
- rolls back invalid/failed attempts
- writes an audit record

## 7. `qa_pipeline/modules/playwright_ts_generator/enterprise_add_new_tests.py`

This remains the compatibility generation engine for simpler/single-page frameworks. It has been patched to consume the architecture plan and respect RACPAD paths, aliases and page-object rules, but strict RACPAD multi-page flows are routed to the architecture-Codex engine rather than this compatibility path.

## 8. `.codex/config.toml`, `.mcp.json`, `.vscode/mcp.json`

These configure Codex/project MCP access, including Playwright MCP. They configure tool connectivity, while the YAML policies and deterministic Python checks control what generated changes are allowed.

## Rule precedence

For architecture-sensitive generation, use this precedence:

1. Human approval policy and safety restrictions.
2. Detected target repository structure and executable source evidence.
3. RACPAD/framework profile.
4. Universal Playwright rules.
5. Existing module/spec/page conventions.
6. Browser-grounded MCP/Codegen evidence for missing UI details.
7. AI preference only where the above sources do not decide the issue.

This prevents the model from inventing a generic structure when the repository already defines a stronger convention.

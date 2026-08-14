# RACPAD Architecture-Aware Codegen Enhancement Report

## Objective

Version 1.1.0 upgrades the Code Generation Agent from a generic Playwright generator into an architecture-aware generator that can learn and preserve enterprise framework conventions before it writes code. The attached RACPAD framework was used as the reference architecture for this enhancement; the framework itself is not embedded in this deliverable.

## RACPAD architecture learned

The framework is not a conventional root-level `tests/` + `pages/` project. The agent learned these important boundaries:

- Playwright executable specs: `src/test/specs/<module>/**/*.spec.ts`
- Reusable page objects, locators and page methods: `src/main/pages/<module>/**/*.ts`
- Shared page objects: `src/main/pages/shared/**/*.ts`
- Module fixtures: `src/test/resources/fixtures/<module>/**/*.ts`
- Test data: `src/test/resources/testData/<module>/**/*.{yaml,yml}`
- Data loaders: `src/test/resources/data-loader/<module>/**/*.ts`
- Test suites: `src/test/resources/testSuites/<module>/**/*`
- Base UI abstractions: `src/main/ui_base/**/*.ts`
- Environment/configuration: `src/main/config/**/*.ts`
- TypeScript aliases such as `@pages/*`, `@fixtures/*`, `@testData/*`, and `@config/*`
- Playwright projects are derived from immediate module directories below `src/test/specs`.

The analyzed reference contained 17 module directories, 60 Playwright spec files, 68 page TypeScript files, 55 fixture TypeScript files, and 85 YAML test-data files.

## Why the old generic strategy was unsafe

A simple generator can put a spec in the correct directory and still violate the framework. RACPAD flows can cross multiple page objects in one testcase. For example, an existing inventory search workflow moves through login, home/navigation, inventory menu/grid and item-search page abstractions. A one-page generator can incorrectly place all new methods on the first detected page object.

Version 1.1.0 therefore treats an existing executable spec as an architecture blueprint and reconstructs page-object transitions before deciding where each testcase step belongs. When a RACPAD scenario is detected as multi-page, the old single-page compatibility path is blocked in strict mode.

## Generation decision model

For every testcase the agent now performs this sequence:

1. Normalize the supplied functional testcase document.
2. Learn the repository layout and TypeScript aliases.
3. Identify the target module from explicit input plus existing framework evidence.
4. Profile that module's dominant fixture/test/data style.
5. Search existing specs for the closest executable workflow.
6. Build a page-transition/call graph from existing page return types and spec usage.
7. Search existing page methods and locators for reusable behavior.
8. Prefer a composite method when it already satisfies several low-level functional steps.
9. Reuse existing page classes, fixtures, aliases, environment resolvers and YAML contracts.
10. Create a new locator/method only when no adequate reusable element exists.
11. Place new reusable UI behavior in the owning module page class, not in the spec.
12. Use Playwright MCP / browser grounding and Playwright Codegen as evidence for genuinely missing locators.
13. Generate the TypeScript spec under `src/test/specs/<module>`.
14. Apply deterministic architecture checks after AI/Codex edits.
15. Run Playwright discovery (`--list`) when the target repository has dependencies installed.
16. Roll back the attempted changes if an architecture or Playwright validation gate fails.

## Reuse hierarchy

The generator uses this order before creating anything:

1. Existing complete workflow / analog spec.
2. Existing composite page method.
3. Existing page method.
4. Existing locator in the correct page object.
5. Existing BasePage/helper behavior.
6. Browser-grounded new locator and a new page method in the correct owning page file.
7. New module page file only when the domain/page does not already exist.

Raw browser selectors are not accepted in a generated RACPAD spec when the framework has a page-object layer.

## Module-specific behavior

The agent does not impose one fixture style across the repository. It learns the target module. If an existing module predominantly uses a custom `test` fixture, the generator preserves that style. If the module predominantly uses `testDetails.each(...)`, the generator preserves that instead. The same principle applies to YAML/data-loader contracts and imports.

## BDD / Cucumber handling

The reference RACPAD repository does not currently contain native `.feature` files or an installed Cucumber runtime. Version 1.1.0 therefore does not silently add Cucumber dependencies or configuration.

When BDD output is requested for such a repository, the agent produces a human-review proposal for an additive structure such as:

- `src/test/features/<module>/<feature>.feature`
- `src/test/step-definitions/<module>/<feature>.steps.ts`
- `src/test/resources/cucumber/world.ts`

The proposed step definitions are constrained to call existing/reused page methods instead of duplicating selectors. Package/configuration changes remain approval-gated.

## Framework-standard proposals

The architecture checker can make human-review recommendations without silently changing foundation files. In the reference RACPAD framework it detected these categories:

- Same-stem `.js` files beside authoritative `.ts` source files. In `src`, 232 TypeScript files had JavaScript twins.
- Both TypeScript and JavaScript Playwright configuration variants are present.
- Native Cucumber runtime is not currently installed/configured.
- Environment/configuration code contains fallback credential/PIN-literal patterns that should be moved to an approved secret mechanism.

These findings do not authorize automatic foundation edits.

## Safety behavior

- Generated specs must stay inside the learned module project.
- The agent never writes a same-stem `.js` file when `.ts` is authoritative.
- Existing shared pages require stronger review than module-local pages.
- `package.json`, lockfiles, Playwright config, TypeScript config, BasePage, fixture contracts, reporters and global setup/teardown are proposal-only by default.
- Framework-foundation changes require the explicit `FRAMEWORK_UPDATE_APPROVED` token.
- Multi-page RACPAD generation fails safely if the architecture-Codex path is unavailable; it does not fall back to an unsafe one-page write.

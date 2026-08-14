from __future__ import annotations
import argparse, json, os
from pathlib import Path
from .common import emit, doctor, configure_codex_mcp, codex_exec, ARTIFACTS, read_json, write_json, which
from .contracts import handoff
from .source_adapter import adapt
from .framework_architecture import analyze_framework, build_generation_plan, standards_advice, architecture_prompt, validate_changed_paths, load_rules

ROLE='codegen'
import os; os.environ.setdefault('ASTRAHEAL_CODEX_SANDBOX','workspace-write')

def _load(args):
    from qa_pipeline.modules.playwright_ts_generator.controller import load_functional_testcases_enterprise
    data,name,meta=adapt(args.source)
    result=load_functional_testcases_enterprise(feature=args.feature, uploaded_bytes=data, uploaded_name=name, source_mode=args.source_mode)
    result['source_adapter']=meta
    return result

def cmd_normalize(args): return emit(_load(args), args.out)

def cmd_analyze(args):
    from qa_pipeline.agents.existing_framework_control.controller import analyze_existing_framework
    return emit(analyze_existing_framework(args.framework, provider=args.provider, model=args.model, base_url=args.base_url), args.out)

def _normalized_payload(loaded: dict):
    payload = loaded.get('testcases') if isinstance(loaded, dict) else None
    return payload if isinstance(payload, dict) else loaded

def cmd_framework_profile(args):
    result = analyze_framework(args.framework, module_hint=args.module_name, feature=args.feature, persist=True)
    return emit(result, args.out)

def cmd_standards_check(args):
    profile = analyze_framework(args.framework, module_hint=args.module_name, feature=args.feature, persist=True)
    result = {
        'ok': bool(profile.get('ok')),
        'framework_family': profile.get('family'),
        'module': profile.get('module'),
        'standards_advice': profile.get('standards_advice') or standards_advice(profile),
        'profile_artifact': profile.get('profile_artifact', ''),
        'message': 'No framework foundation file was modified. Recommendations require explicit human approval.',
    }
    return emit(result, args.out)

def cmd_rules(args):
    return emit({'ok': True, 'rule_files': {
        'core': 'rules/playwright-core.yaml',
        'framework_profile': 'rules/profiles/racpad.yaml',
        'human_change_policy': 'rules/human-change-policy.yaml',
        'codex_instruction_layer': 'AGENTS.md',
        'python_enforcement': ['astra_cli/framework_architecture.py', 'qa_pipeline/modules/playwright_ts_generator/enterprise_add_new_tests.py'],
    }, 'rules': load_rules()}, args.out)

def cmd_plan_generation(args):
    loaded = _load(args)
    if not loaded.get('ok'):
        return emit(loaded, args.out)
    payload = _normalized_payload(loaded)
    scenarios = payload.get('scenarios') or [] if isinstance(payload, dict) else []
    result = build_generation_plan(args.framework, args.feature, scenarios, module_hint=args.module_name)
    result['source_adapter'] = loaded.get('source_adapter')
    return emit(result, args.out)

def cmd_generate(args):
    loaded = _load(args)
    if not loaded.get('ok'):
        return emit(loaded, args.out)
    normalized = _normalized_payload(loaded)
    architecture_profile: dict = {}
    architecture_plan: dict = {}
    previous_plan_env = os.getenv('ASTRAHEAL_ARCHITECTURE_PLAN')
    effective_test_folder = args.target_test_folder
    if args.framework and args.architecture_mode != 'off':
        architecture_profile = analyze_framework(args.framework, module_hint=args.module_name, feature=args.feature, persist=True)
        if not architecture_profile.get('ok'):
            return emit(architecture_profile, args.out)
        if args.architecture_mode == 'strict' and architecture_profile.get('racpad_signature') and not architecture_profile.get('module'):
            return emit({
                'ok': False, 'needs_user_input': True,
                'message': 'RACPAD architecture detected but module resolution is ambiguous. Pass --module-name with an existing src/test/specs/<module> folder.',
                'candidates': (architecture_profile.get('module_resolution') or {}).get('candidates', []),
            }, args.out)
        scenarios = (normalized.get('scenarios') or []) if isinstance(normalized, dict) else []
        architecture_plan = build_generation_plan(args.framework, args.feature, scenarios, module_hint=args.module_name)
        if not architecture_plan.get('ok'):
            return emit(architecture_plan, args.out)
        if architecture_plan.get('plan_artifact'):
            os.environ['ASTRAHEAL_ARCHITECTURE_PLAN'] = str(architecture_plan['plan_artifact'])
        spec_directory = str(architecture_plan.get('spec_directory') or '')
        if not effective_test_folder and spec_directory and '<module>' not in spec_directory:
            effective_test_folder = spec_directory
    try:
        use_architecture_codex = bool(
            args.framework and architecture_plan and
            (
                args.generation_engine == 'architecture-codex'
                or (
                    args.generation_engine == 'auto'
                    and architecture_plan.get('framework_family') == 'racpad_enterprise_playwright'
                    and which('codex')
                )
            )
        )
        if (
            args.framework
            and architecture_plan.get('framework_family') == 'racpad_enterprise_playwright'
            and architecture_plan.get('contains_multi_page_flow')
            and not use_architecture_codex
        ):
            return emit({
                'ok': False,
                'safe_stop': True,
                'reason': 'multi_page_racpad_requires_architecture_codex',
                'message': 'RACPAD multi-page flow detected. The compatibility generator is intentionally blocked because collapsing this flow into one page object can create methods/locators in the wrong class. Install/authenticate Codex CLI or run --generation-engine architecture-codex.',
                'architecture_plan': architecture_plan,
                'framework_standards_advice': architecture_profile.get('standards_advice') or {},
            }, args.out)
        if use_architecture_codex:
            from .architecture_codegen import generate_with_codex
            allow_foundation = str(args.approve_framework_updates or '') == 'FRAMEWORK_UPDATE_APPROVED'
            result = generate_with_codex(
                args.framework,
                architecture_plan,
                normalized if isinstance(normalized, dict) else {},
                allow_foundation_changes=allow_foundation,
                validate=not args.no_validate,
            )
        else:
            from qa_pipeline.modules.playwright_ts_generator.controller import (
                generate_existing_framework_extension_enterprise,
                generate_new_playwright_framework,
            )
            if args.framework:
                result = generate_existing_framework_extension_enterprise(
                    framework_path=args.framework,
                    feature=args.feature,
                    provider=args.provider,
                    model=args.model,
                    base_url=args.base_url,
                    target_test_folder=effective_test_folder,
                    target_page_file=args.target_page_file,
                    target_locator_file=args.target_locator_file,
                    placement_mode=args.placement_mode,
                    allow_new_support_files=not args.no_new_support_files,
                    validate_generated=not args.no_validate,
                    bdd_output_mode='playwright_specs',
                    use_walkthrough_evidence=args.walkthrough_evidence,
                    require_walkthrough_evidence=args.require_walkthrough,
                    execute_generated_after_creation=False,
                    browser_grounded_generation=not args.no_browser_grounding,
                    grounding_headed=not args.grounding_headless,
                    grounding_browser_name=args.browser,
                    allow_grounding_mutations=not args.grounding_read_only,
                    use_codegen_capture=not args.no_codegen_capture,
                )
            else:
                result = generate_new_playwright_framework(
                    args.feature, provider=args.provider, model=args.model, base_url=args.base_url
                )

        if isinstance(result, dict):
            result['generation_engine_selected'] = 'architecture-codex' if use_architecture_codex else 'compatibility'
            result['architecture_profile'] = architecture_profile
            result['architecture_plan'] = architecture_plan
            if args.framework and architecture_plan:
                changed = result.get('changed_files') or result.get('source_files') or []
                # Architecture-Codex already includes this gate, but rerunning it is harmless and
                # makes the handoff shape consistent across both engines.
                result['architecture_validation'] = validate_changed_paths(
                    args.framework,
                    changed,
                    str(architecture_plan.get('module') or ''),
                    str(architecture_plan.get('framework_family') or ''),
                )
                result['framework_standards_advice'] = architecture_profile.get('standards_advice') or {}

        if args.framework and args.bdd_output in {'cucumber', 'both'} and isinstance(normalized, dict):
            from .bdd_codegen import generate as generate_bdd
            result['bdd'] = generate_bdd(
                args.framework,
                args.feature,
                normalized,
                args.bdd_output,
                args.approve_cucumber_runtime,
                architecture_plan=architecture_plan,
            )

        # Compatibility engine may still request a second Codex audit/correction pass.
        # Architecture-Codex already used Codex as the primary generator, so do not run it twice.
        if args.codex_review and args.framework and not use_architecture_codex:
            allow_foundation = str(args.approve_framework_updates or '') == 'FRAMEWORK_UPDATE_APPROVED'
            if architecture_plan:
                prompt = architecture_prompt(
                    architecture_plan,
                    normalized if isinstance(normalized, dict) else {},
                    allow_foundation_changes=allow_foundation,
                )
            else:
                prompt = (
                    f"You are the AstraHeal Code Generation Agent. Review only the just-generated Playwright TypeScript/Cucumber code under {Path(args.framework).resolve()}.\n"
                    "Preserve the target framework architecture, reuse existing locators/page methods/fixtures, never invent credentials, prefer Playwright role/test-id locators proven by code/MCP/codegen evidence, avoid hard waits, and do not broaden scope. Fix compile/test-discovery issues only. Return a concise JSONL audit through Codex events."
                )
            result['codex_review'] = codex_exec(prompt, cwd=args.framework, sandbox='workspace-write')

        out = args.out or str(ARTIFACTS / 'handoffs' / f'{args.feature}-generation-handoff.json')
        return emit(
            handoff(
                'astra.codegen',
                result,
                feature=args.feature,
                framework_path=str(Path(args.framework).expanduser().resolve()) if args.framework else '',
            ),
            out,
        )
    finally:
        if previous_plan_env is None:
            os.environ.pop('ASTRAHEAL_ARCHITECTURE_PLAN', None)
        else:
            os.environ['ASTRAHEAL_ARCHITECTURE_PLAN'] = previous_plan_env

def cmd_codegen_start(args):
    from qa_pipeline.modules.playwright_ts_generator.codegen_capture import start_codegen_capture
    return emit(start_codegen_capture(framework_path=args.framework,feature=args.feature,base_url=args.base_url,scenario_id=args.scenario_id,browser=args.browser),args.out)
def cmd_codegen_status(args):
    from qa_pipeline.modules.playwright_ts_generator.codegen_capture import session_status
    return emit(session_status(args.session_id),args.out)
def cmd_codegen_stop(args):
    from qa_pipeline.modules.playwright_ts_generator.codegen_capture import stop_and_import_codegen_capture
    return emit(stop_and_import_codegen_capture(args.session_id),args.out)
def cmd_codex(args): return emit(codex_exec(args.prompt,cwd=args.framework or Path.cwd(),sandbox='workspace-write'),args.out)


def cmd_registry(args):
    from qa_pipeline.core.agent_registry import get_agent_registry
    return emit({'ok': True, 'count': len(get_agent_registry()), 'agents': get_agent_registry()}, args.out)

def cmd_platform_status(args):
    from qa_pipeline.agents.phase1_foundation.doctor import run_doctor
    from qa_pipeline.core.docker_stack import docker_status
    from qa_pipeline.integrations.observability import enterprise_stack_status, langsmith_status
    from qa_pipeline.mcp.playwright_mcp import mcp_status
    from qa_pipeline.agents.phase6_reporting_governance.model_validation_agent import model_validation_matrix
    from qa_pipeline.agents.phase6_reporting_governance.governance_agent import governance_checklist
    return emit({
        'ok': True,
        'environment': run_doctor(),
        'docker': docker_status(),
        'enterprise_stack': enterprise_stack_status(),
        'langsmith': langsmith_status(),
        'playwright_mcp': mcp_status(headless=args.headless, probe_server=args.probe_mcp),
        'model_validation': model_validation_matrix(),
        'governance': governance_checklist(),
        'note': 'GUI service is intentionally not started by this CLI build.'
    }, args.out)

def cmd_docker(args):
    from qa_pipeline.core.docker_stack import docker_status, docker_start, docker_stop, docker_logs, docker_pull
    if args.action == 'status': result=docker_status()
    elif args.action == 'start': result=docker_start(include_ollama=args.ollama, include_gui=False, include_observability=not args.no_observability, include_mcp=not args.no_mcp)
    elif args.action == 'stop': result=docker_stop()
    elif args.action == 'pull': result=docker_pull()
    else: result=docker_logs(args.service,args.tail)
    return emit(result,args.out)

def cmd_mcp_status(args):
    from qa_pipeline.mcp.playwright_mcp import mcp_status
    return emit(mcp_status(headless=args.headless,probe_server=args.probe_server,probe_timeout=args.timeout),args.out)

def cmd_jira_status(args):
    from qa_pipeline.integrations.jira_client import jira_status
    return emit(jira_status(args.base_url,args.username,os.getenv(args.token_env,'')),args.out)

def cmd_jira_fetch(args):
    from qa_pipeline.integrations.jira_client import JiraCredentials,JiraClient,epic_to_source_text
    creds=JiraCredentials.from_values(args.base_url,args.username,os.getenv(args.token_env,''))
    bundle=JiraClient(creds).fetch_epic_with_children(args.epic,max_results=args.max_results)
    text=epic_to_source_text(bundle)
    source_out=Path(args.source_out).expanduser().resolve() if args.source_out else ARTIFACTS/'jira'/f'{args.epic.lower()}-source.txt'
    source_out.parent.mkdir(parents=True,exist_ok=True); source_out.write_text(text,encoding='utf-8')
    result={'ok':True,'epic':args.epic.upper(),'child_count':bundle.get('count',0),'source_file':str(source_out),'search_attempts':bundle.get('search_attempts',[]),'jql_errors':bundle.get('jql_errors',[])}
    if args.generate_functional_tests:
        from qa_pipeline.agents.phase2_source_intake_rag.parallel_testcase_generation import generate_one_text_source
        result['functional_testcases']=generate_one_text_source(text,args.feature or args.epic.lower().replace('-','_'),'jira_epics',args.base_url)
    return emit(result,args.out)

def cmd_functional_tests(args):
    from qa_pipeline.agents.phase2_source_intake_rag.parallel_testcase_generation import generate_one_text_source
    text=Path(args.source).expanduser().read_text(encoding='utf-8',errors='replace')
    return emit(generate_one_text_source(text,args.feature,args.source_type,args.base_url),args.out)

def cmd_parallel_functional_tests(args):
    from qa_pipeline.agents.phase2_source_intake_rag.parallel_testcase_generation import generate_parallel
    raw=read_json(args.items)
    items=raw.get('items') if isinstance(raw,dict) else raw
    if not isinstance(items,list): return emit({'ok':False,'message':'Expected JSON object with an items array.'},args.out)
    return emit(generate_parallel(items,args.source_type,args.base_url,args.workers),args.out)

def cmd_crawl(args):
    from qa_pipeline.agents.phase3_reuse_aware_codegen.dynamic_crawler import crawl_dynamic_page
    return emit(crawl_dynamic_page(args.base_url,args.feature,args.headed),args.out)

def cmd_review(args):
    from qa_pipeline.agents.phase4_review_execution.reviewer import run_review
    return emit(run_review(skip_npm=args.skip_npm),args.out)

def cmd_pr_metadata(args):
    from qa_pipeline.agents.phase4_review_execution.pr_automation import build_pr_metadata
    return emit(build_pr_metadata(args.feature),args.out)

def cmd_report(args):
    from qa_pipeline.agents.phase6_reporting_governance.reporter import generate_summary,generate_enterprise_html_report
    summary=generate_summary(); html=generate_enterprise_html_report()
    return emit({'ok':True,'summary':str(summary),'enterprise_html':str(html)},args.out)

def cmd_governance(args):
    from qa_pipeline.agents.phase6_reporting_governance.governance_agent import governance_checklist
    from qa_pipeline.agents.phase6_reporting_governance.model_validation_agent import model_validation_matrix
    from qa_pipeline.agents.phase6_reporting_governance.drift_maintenance_agent import check_drift
    return emit({'ok':True,'governance':governance_checklist(),'model_validation':model_validation_matrix(),'drift':check_drift()},args.out)

def build():
    p=argparse.ArgumentParser(prog='astra-codegen',description='Standalone AstraHeal Playwright TypeScript code-generation agent')
    sp=p.add_subparsers(dest='cmd',required=True)
    d=sp.add_parser('doctor'); d.add_argument('--framework',default=''); d.set_defaults(fn=lambda a:emit(doctor(ROLE,a.framework)))
    m=sp.add_parser('configure-mcp'); m.add_argument('--headless',action='store_true'); m.set_defaults(fn=lambda a:emit(configure_codex_mcp(a.headless)))
    for name,fn in [('normalize',cmd_normalize),('generate',cmd_generate)]:
        x=sp.add_parser(name); x.add_argument('--source',required=True); x.add_argument('--feature',required=True); x.add_argument('--source-mode',default='auto',choices=['auto','bdd','gherkin','cucumber','jira']); x.add_argument('--out',default='')
        if name=='generate':
            x.add_argument('--framework',default=''); x.add_argument('--provider',default='codex'); x.add_argument('--model',default=''); x.add_argument('--base-url',default=os.getenv('BASE_URL',''))
            x.add_argument('--target-test-folder',default=''); x.add_argument('--target-page-file',default=''); x.add_argument('--target-locator-file',default=''); x.add_argument('--placement-mode',default='confirm_if_ambiguous')
            x.add_argument('--no-new-support-files',action='store_true'); x.add_argument('--no-validate',action='store_true'); x.add_argument('--walkthrough-evidence',action='store_true'); x.add_argument('--require-walkthrough',action='store_true')
            x.add_argument('--no-browser-grounding',action='store_true'); x.add_argument('--grounding-headless',action='store_true'); x.add_argument('--grounding-read-only',action='store_true'); x.add_argument('--browser',default='chromium'); x.add_argument('--no-codegen-capture',action='store_true')
            x.add_argument('--bdd-output',default='playwright',choices=['playwright','cucumber','both']); x.add_argument('--approve-cucumber-runtime',action='store_true'); x.add_argument('--codex-review',action='store_true')
            x.add_argument('--module-name',default='',help='Target framework module, e.g. inventory or accountmanagement for RACPAD.')
            x.add_argument('--architecture-mode',default='strict',choices=['strict','auto','off'],help='strict enforces learned framework placement/reuse contracts; off preserves legacy generic behavior.')
            x.add_argument('--generation-engine',default='auto',choices=['auto','architecture-codex','compatibility'],help='auto prefers the architecture-first Codex engine for RACPAD when Codex CLI is available; compatibility uses the preserved AstraHeal generator.')
            x.add_argument('--approve-framework-updates',default='',help='Exact token FRAMEWORK_UPDATE_APPROVED permits Codex to apply proposal-only foundation changes.')
        x.set_defaults(fn=fn)
    a=sp.add_parser('analyze-framework'); a.add_argument('--framework',required=True); a.add_argument('--provider',default='codex'); a.add_argument('--model',default=''); a.add_argument('--base-url',default=''); a.add_argument('--out',default=''); a.set_defaults(fn=cmd_analyze)
    a=sp.add_parser('framework-profile'); a.add_argument('--framework',required=True); a.add_argument('--module-name',default=''); a.add_argument('--feature',default=''); a.add_argument('--out',default=''); a.set_defaults(fn=cmd_framework_profile)
    a=sp.add_parser('standards-check'); a.add_argument('--framework',required=True); a.add_argument('--module-name',default=''); a.add_argument('--feature',default=''); a.add_argument('--out',default=''); a.set_defaults(fn=cmd_standards_check)
    a=sp.add_parser('rules'); a.add_argument('--out',default=''); a.set_defaults(fn=cmd_rules)
    a=sp.add_parser('plan-generation'); a.add_argument('--source',required=True); a.add_argument('--feature',required=True); a.add_argument('--framework',required=True); a.add_argument('--module-name',default=''); a.add_argument('--source-mode',default='auto',choices=['auto','bdd','gherkin','cucumber','jira']); a.add_argument('--out',default=''); a.set_defaults(fn=cmd_plan_generation)
    s=sp.add_parser('codegen-start'); s.add_argument('--framework',required=True); s.add_argument('--feature',required=True); s.add_argument('--base-url',default=''); s.add_argument('--scenario-id',default=''); s.add_argument('--browser',default='chromium'); s.add_argument('--out',default=''); s.set_defaults(fn=cmd_codegen_start)
    s=sp.add_parser('codegen-status'); s.add_argument('--session-id',required=True); s.add_argument('--out',default=''); s.set_defaults(fn=cmd_codegen_status)
    s=sp.add_parser('codegen-stop'); s.add_argument('--session-id',required=True); s.add_argument('--out',default=''); s.set_defaults(fn=cmd_codegen_stop)
    c=sp.add_parser('codex'); c.add_argument('--framework',default=''); c.add_argument('--prompt',required=True); c.add_argument('--out',default=''); c.set_defaults(fn=cmd_codex)
    z=sp.add_parser('registry'); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_registry)
    z=sp.add_parser('platform-status'); z.add_argument('--headless',action='store_true'); z.add_argument('--probe-mcp',action='store_true'); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_platform_status)
    z=sp.add_parser('docker'); z.add_argument('action',choices=['status','start','stop','pull','logs']); z.add_argument('--ollama',action='store_true'); z.add_argument('--no-observability',action='store_true'); z.add_argument('--no-mcp',action='store_true'); z.add_argument('--service',default=''); z.add_argument('--tail',type=int,default=120); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_docker)
    z=sp.add_parser('mcp-status'); z.add_argument('--headless',action='store_true'); z.add_argument('--probe-server',action='store_true'); z.add_argument('--timeout',type=int,default=20); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_mcp_status)
    z=sp.add_parser('jira-status'); z.add_argument('--base-url',default=os.getenv('JIRA_URL','')); z.add_argument('--username',default=os.getenv('JIRA_USERNAME',os.getenv('JIRA_EMAIL',''))); z.add_argument('--token-env',default='JIRA_API_TOKEN'); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_jira_status)
    z=sp.add_parser('jira-fetch'); z.add_argument('--epic',required=True); z.add_argument('--base-url',default=os.getenv('JIRA_URL','')); z.add_argument('--username',default=os.getenv('JIRA_USERNAME',os.getenv('JIRA_EMAIL',''))); z.add_argument('--token-env',default='JIRA_API_TOKEN'); z.add_argument('--max-results',type=int,default=200); z.add_argument('--source-out',default=''); z.add_argument('--generate-functional-tests',action='store_true'); z.add_argument('--feature',default=''); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_jira_fetch)
    z=sp.add_parser('functional-tests'); z.add_argument('--source',required=True); z.add_argument('--feature',required=True); z.add_argument('--source-type',default='manual'); z.add_argument('--base-url',default=os.getenv('BASE_URL','')); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_functional_tests)
    z=sp.add_parser('parallel-functional-tests'); z.add_argument('--items',required=True); z.add_argument('--source-type',default='jira_epics'); z.add_argument('--base-url',default=os.getenv('BASE_URL','')); z.add_argument('--workers',type=int,default=4); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_parallel_functional_tests)
    z=sp.add_parser('crawl'); z.add_argument('--base-url',required=True); z.add_argument('--feature',default='feature'); z.add_argument('--headed',action='store_true'); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_crawl)
    z=sp.add_parser('review'); z.add_argument('--skip-npm',action='store_true'); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_review)
    z=sp.add_parser('pr-metadata'); z.add_argument('--feature',default='feature'); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_pr_metadata)
    z=sp.add_parser('report'); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_report)
    z=sp.add_parser('governance'); z.add_argument('--out',default=''); z.set_defaults(fn=cmd_governance)
    return p

def main():
    a=build().parse_args(); raise SystemExit(a.fn(a))
if __name__=='__main__': main()

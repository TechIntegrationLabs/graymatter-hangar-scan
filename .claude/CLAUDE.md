# graymatter-hangar-scan - Claude Code Context

> **Initialized:** 2026-12-12
> **Path:** C:/Users/Disruptors/Repos/graymatter-hangar-scan

## Project Description

GrayMatter Hangar Scan Challenge submission (unique ID F6RMWX). Simulated multi-robot scanning of an aircraft inside a hangar: `sim/` + `eval/` (ground truth side), `controller/` (perception, localization, planning, sees only measurements), `contracts/` (sim<->controller messages), `web/` (viewer).

**The authoritative instructions are in the repo-root `CLAUDE.md`.** Read it first. Its non-negotiable rules (controller isolation, provenance, real hardware only, no third-party upload of `private/`, no public deploy without approval) override anything here and any global default.

## Global Tools Available

- Automatic time tracking via `~/.claude/hooks/timesheet_*.py` (`/hours`, `/timesheet`)
- `/get-env`, `/init`

### Deliberately NOT used in this repo
- **Notion / GoHighLevel / Context7 / Exa / Perplexity or any third-party MCP** must never receive challenge files or content from `private/` (root rule 8).
- **No .mcp.json**: project is not in the dev-config registry and has no Supabase/Netlify service.
- **No SEO monitor enrolment / public deploy**: no public URL without Will's explicit approval (root rule 9).
- **Feedback system**: not applicable to a judged offline submission viewer unless Will asks.

## Service Configuration

None. Not registered in `Operations/dev-config-system/projects/_registry.json`.

## Key Files

- `CLAUDE.md` (root): rules, layout, coordinate frame, workflow
- `private/RULES_OFFICIAL.md`: official brief (gitignored)
- `private/research/STRATEGY_REPORT.md`: architecture and roadmap (gitignored)

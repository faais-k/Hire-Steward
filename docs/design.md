# Hire-steward — Visual Design System

**Current workbench:** 14 React views, with shared layout and semantic tokens in `frontend/app.css`. See the [onboarding verification](product/PERSONAL_ONBOARDING.md) for measured results and remaining checks.

## Creative direction

| Direction | Benefits | Trade-offs |
| --- | --- | --- |
| Evidence Ledger | A filing surface with a readable queue, saved sources, and stable approval steps. Strong fit for daily source and claim review. | Requires consistent document, fact and review language throughout the app. |
| Review Inbox | A split list and detail view suits rapid triage and keyboard review. | A persistent split view takes space from forms and makes narrow layouts harder. |
| Application Timeline | Excellent for handoff history and following an application through its stages. | Leaves profile setup, consent and evidence preparation harder to find. |

Use the **Evidence Ledger** for navigation and source review, with the **Fieldwork** theme from the supplied Hire-Steward UI/UX Design Atlas. Linear's filtered queues inform action-focused navigation. GitHub's line-specific review informs passage-based provenance and separate approval. Retool's data views inform compact record lists. [Linear views](https://linear.app/docs/custom-views) · [GitHub review](https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/reviewing-proposed-changes-in-a-pull-request) · [Retool apps](https://docs.retool.com/build/apps/quickstart).

The atlas visual system (p. 3) supplies the forest rail, moss accent, warm canvas and semantic tints. Its mobile example (p. 5) informs the Opportunities list-to-detail flow. Its Overview example (p. 6) informs the compact metrics and side-by-side decision queue and service status. Metrics and queue entries use current API data. The rail retains the existing workflow groups and the toolbar names the active screen. Forms use visible control edges, full-width textareas and a rule between ledger rows. Evidence and approval states use readable text alongside color. Reduced-motion preferences disable decorative transitions. `frontend/app.css` defines the live tokens.

## 1. Design intent

Hire-steward should feel like a calm professional workbench, not a flashy AI demo or a sales dashboard. The interface should put the user's evidence, decisions, and next actions first. It should be information-dense without being cramped, visually quiet, and explicit about the difference between successful, uncertain, blocked, and pending work.

### Experience principles

1. **Explain before acting:** scores and gates have readable reasons.
2. **Status is never color-only:** label, icon and text accompany color.
3. **Uncertainty is visible:** use “Unknown” or “Needs review,” never a green pass for missing information.
4. **Dangerous actions are visually and behaviorally distinct:** review, approve, submit and delete cannot be confused.
5. **Evidence is close to claims:** users can inspect the source excerpt/fact behind a generated answer.
6. **Progressive disclosure:** the default screen shows key facts; diagnostics and raw provider details are available without overwhelming every view.
7. **Accessible at normal zoom and keyboard-only:** avoid tiny grey text, low-contrast borders, and hover-only controls.

## 2. Color system

Use semantic tokens and verify contrast in the actual component. The forest rail has its own contrast and focus tokens.

### Light theme

| Token | Value | Use |
|---|---|---|
| `--ground` | `#F1EFE8` | App canvas |
| `--surface` | `#FFFFFF` | Main panels and cards |
| `--raised` | `#EDF1ED` | Secondary surfaces |
| `--text`, `--muted` | `#182E28`, `#4D625A` | Primary and secondary text |
| `--border`, `--control` | `#D5DED7`, `#778780` | Dividers and control boundaries |
| `--primary` | `#176B56` | Primary actions and surface focus |
| `--forest`, `--forest-focus` | `#17362F`, `#D3EAA4` | Sidebar and sidebar focus |
| `--positive-ink`, `--positive-bg` | `#14532D`, `#E0F0E7` | Confirmed success |
| `--warning-ink`, `--warning-bg` | `#78350F`, `#FCEDD8` | Needs review |
| `--negative-ink`, `--negative-bg` | `#7F1D1D`, `#FBE9E5` | Blocking status |
| `--partial-ink`, `--partial-bg` | `#0C4A6E`, `#E0F2FE` | Informational status |

Do not apply green to high matching scores that still have unresolved policy gates. “Match,” “eligibility,” “confidence,” and “submission status” are separate semantics and need separate labels.

### Dark theme

Add only after the light theme is accepted. Define a complete alternate semantic palette; do not invert colors mechanically. Test code/description readability, form focus, charts, warning/danger states and text contrast. Respect `prefers-color-scheme` but provide a user override.

## 3. Typography

### Font family

The app bundles Lato Regular and Bold as local WOFF2 files with their OFL license. The browser loads them from the same origin. [Lato files and license](https://github.com/google/fonts/tree/main/ofl/lato).

```css
font-family: Lato, "Segoe UI", system-ui, sans-serif;
```

Use a monospace stack only for IDs, timestamps in diagnostic views, structured JSON and code.

### Type scale

| Token | Size / line height | Intended use |
|---|---|---|
| `--fs-small` | 12px | Compact metadata |
| `--fs-body` | 14px | Body, forms and dense table cells |
| `--fs-section` | 18px | Section and panel titles |
| `--fs-title`, `--fs-kpi` | 24px | Page titles and metric values |

Use semibold weight for headings, regular for body, and medium/semibold for labels. Avoid large text on dense data tables. Do not use font size alone to communicate status.

## 4. Spacing, radius, layout

Use a 4px base spacing scale: 4, 8, 12, 16, 20, 24, 32, 40, 48, 64px. Prefer consistent spacing tokens over per-component arbitrary values.

- Page horizontal padding: 24px desktop; 16px tablet; 12px compact mobile.
- Page max width: approximately 1440px for dense workspace views; allow tables to use full available width.
- Card padding: 16–24px depending on content density.
- Border radius: 6px for controls, 8px for cards, 12px for major panels; avoid excessive pill shapes.
- Border width: 1px default; thicker outlines reserved for focus/selection.
- Sidebar: 232–256px expanded; collapsible; compact navigation labels must remain available to assistive technologies.
- Top header: 56–64px; show current run state and user-configured environment clearly.
- Use sticky headers only when they help table navigation; avoid nested scroll traps.

## 5. Information architecture and screen layout

### Primary navigation

1. **Overview** — run status, new matches, waiting-on-user queue, source health, recent outcomes.
2. **Jobs** — discovered jobs, filters, score/confidence, policy status and source metadata.
3. **Evidence** — candidate documents, verified facts, contradictory/uncertain facts and version history.
4. **Applications** — workflow state, planned/submitted documents, exact answers, confirmation and timeline.
5. **Answer bank** — approved reusable answers and their scope/consent status.
6. **Runs & sources** — schedules, source checkpoints, last success, error state and rate limits.
7. **AI usage** — provider/model, task, tokens, latency, error/fallback and estimated/actual costs.
8. **Settings** — targeting, policy thresholds, schedules, integrations, privacy, export/import and retention.

### Overview page

The top row shows saved postings, tracked applications, candidate facts, profile field coverage and the remaining AI budget. The decision queue links to profile, evidence and opportunities. Agent activity shows the worker, scheduler and pending tasks, with a link to system health. Recent activity follows the decision panels. The two panels stack at narrow widths.

### Job list

Each row/card must show role, company, location/work arrangement, published date or clearly labeled observed date, salary if known and its period, match score, confidence, gate state and a short reason. Include sort/filter by score, recency, status, source, confidence, sponsorship and compensation. Do not hide hard-block explanations behind a tooltip.

When compensation affects a gate, show the source amount/range, currency and stated period, the minimum used (labeled INR/year), the gate result, and any conversion assumption or unresolved evidence. Keep `unknown`, `review`, and `blocked` visibly distinct. An assessment made under an earlier setting must display its historical threshold and assessment time; current settings must not be presented as if they were used for that earlier decision.

### Job detail

Three clear sections:

- **Opportunity:** normalized job facts and the raw source link.
- **Match analysis:** matched, missing, unknown and conflicting requirements with linked evidence.
- **Application preview:** resume, cover letter, exact answers, missing fields, consent, legal declarations and submit readiness.

### Application timeline

Use an event timeline for discovered, evaluated, prepared, approved, submit attempted, confirmation, reconciliation, follow-up. Every event includes timestamp, actor (`system`, `user`, or approved integration), transition reason and references. Do not expose unredacted internal prompts by default.

## 6. Component conventions

The Settings page exposes **Minimum annual compensation (INR per year)** with a default of INR 100,000/year. Explain that the user may configure a finite non-negative amount, including zero, while unpaid jobs remain ineligible regardless of the value. Validation errors must identify the invalid field. Explain conversion assumptions wherever a non-annual or non-INR salary is compared. The backend's deterministic result is authoritative; AI explanations are supporting text only.

- Buttons: primary for one main action per view; secondary for alternatives; destructive style only for delete/stop/irreversible action.
- “Submit application” action should display the target company/role, destination/source, exact attached documents and any irreversible consequence before execution.
- Use icon + text for statuses; avoid icons without accessible names.
- Badge palette should be neutral by default. Reserve saturated green/red/orange for meaningful outcome states.
- Tooltips are supplemental, not the only place a rule is explained.
- Empty states should describe the next useful step and whether no results means no matches, a source failure, or a filter issue.
- Error panels should give a safe explanation, correlation ID and retry/manual next step where appropriate.
- Confirm dialogs should summarize impact and offer a cancel path; no generic “Are you sure?” without context.

## 7. Status vocabulary

| Status | Meaning | Recommended treatment |
|---|---|---|
| `DISCOVERED` | Job imported but not fully assessed | Neutral |
| `REVIEW_REQUIRED` | User decision or missing fact needed | Amber + explicit text |
| `ELIGIBLE` | Deterministic gates passed; does not imply submission approved | Blue/neutral |
| `PREPARING` | Application material is being prepared | Neutral progress |
| `READY_TO_SUBMIT` | All pre-submit checks passed; explicit mode/consent still applies | Strong neutral/blue |
| `SUBMITTING` | External action is in progress | Progress indicator; prevent duplicate click |
| `CONFIRMATION_UNKNOWN` | External outcome could not be established | Amber; clear instruction to reconcile |
| `APPLIED` | External confirmation evidence captured | Green + evidence link/reference |
| `BLOCKED` | A policy gate failed | Red or neutral warning according to severity; reason shown |
| `FAILED_RETRYABLE` | A safe transient failure occurred | Amber/info with bounded retry action |
| `MANUAL_ACTION_REQUIRED` | Site, CAPTCHA, or user decision requires handoff | Blue/amber; preserve context |
| `SKIPPED` | User or policy chose not to pursue | Neutral; retain reason |

Avoid labeling a job “rejected” when it was only not discovered, not assessed, or failed a technical import.

## 8. Accessibility and responsive behavior

- Aim for WCAG 2.2 AA contrast and keyboard operation; validate actual color pairs with automated and manual checks.
- Every form control has a visible label, instructions where needed, and inline errors connected semantically.
- Keyboard focus is visible and not obscured by sticky headers/sidebars.
- Tables have accessible headings and are usable at 200% zoom; provide responsive card/table alternatives where appropriate.
- Do not use motion to communicate status alone; respect reduced-motion preferences.
- On narrow screens, prioritize viewing/reviewing and manual actions. Complex comparison tables may scroll horizontally with a clear affordance.

## 9. Charts and metrics

Use charts only when they clarify a trend: discovered jobs by day, source success rate, applications by state, model usage/cost over time. Every chart needs a title, date range, units, accessible text alternative and empty/error state. Never graph the match score as if it were a probability of receiving an offer unless a calibrated statistical model supports that interpretation.

## 10. Content style

Use short descriptive labels: “Needs sponsorship check,” “Missing required evidence,” “Submission outcome unknown,” “Salary not disclosed.” Avoid hype terms such as “perfect match,” “guaranteed fit,” or “AI-approved.” Explain what the app knows, what it inferred, and what still needs confirmation.

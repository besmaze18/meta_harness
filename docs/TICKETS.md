# Meta Harness — Build Tickets, v1

**Status:** Draft v0.3 · 17 Dec 2026 · Regrouped into four slices after the review of v0.2. Each ticket is a tracer bullet: a thin slice that runs end to end and ships with tests. Work the lowest-numbered ticket whose blockers are closed. "P" items are the owner prerequisites in `SPEC.md` §10.

Ticket numbers changed from v0.2. Nothing has been built against the old numbers.

| Slice | # | Ticket | Blocked by |
|---|---|---|---|
| **1 Spine** | T01 | Skeleton and CI | P4 |
| | T02 | Run record, hash-chained ledger, portal shell | T01 |
| | T03 | Walking-skeleton graph with approval and resume | T02 |
| | T04 | Executor contract, runner, sandbox jobs, stub harness | T03 |
| | T05 | Full lane on the stub: gates, retry ladder, budgets | T04 |
| | T06 | Registry governance gate | T01 |
| | T07 | Policy service and roles | T03 |
| **2 Real agents** | T08 | GitHub and Jira adapters with idempotent writes | T04, P4, P5 |
| | T09 | Model gateway, Intent and Spec agents, hold-out isolation | T08, P2 |
| | T10 | OpenCode adapter, executor assignment, capability registry | T09 |
| | T11 | Kit compiler and catalogue index | T06, T10, P6 |
| | T12 | Runner checks on real builds, Review agent | T10 |
| **3 Kiro and AWS** | T13 | AWS landing: cluster, Helm, Kubernetes sandbox driver | T05, P1 |
| | T14 | Test and Deploy stages | T12, T13 |
| | T15 | Kiro adapter with model check, presets | T10, P3 |
| | T16 | Conformance suite on every harness | T14, T15 |
| **4 Portal and soak** | T17 | Sign-in, branding, run view, approvals inbox | T07 |
| | T18 | Backlog, start run, executor assignment | T10 |
| | T19 | Audit and cost views | T09 |
| | T20 | Connectors, catalogue and projects: read-only, then editable | T11 |
| | T21 | Demo application, seeded backlog, ten clean runs | T16, T20 |

Slice exits

| Slice | Exit |
|---|---|
| 1 | A run goes through every stage on the stub under Compose; killing the orchestrator mid-Build leaves no duplicate; the retry ladder and the two-failure return pass; an unsigned registry entry cannot be enabled |
| 2 | A real ticket goes Jira → Intent → Spec (tests failing, hold-outs withheld) → OpenCode build with Ergo → planted defect caught and corrected → review on a different model family → pull request |
| 3 | The AWS preset (Kiro build, Claude review) takes a ticket to a non-production deploy on the cluster; an invalid Kiro model assignment is refused at save time |
| 4 | The owner completes the demo script in `SPEC.md` §9 ten times in a row with no database or command-line intervention |

Once P1 exists, run the Compose stack on one VM in the AWS account from slice 2 onward; the cluster arrives in slice 3.

---

## Slice 1 — Spine and deterministic core

### T01 — Skeleton and CI
Monorepo layout from `ARCHITECTURE.md` §9. Compose stack with `api`, `postgres` and an S3-compatible store (SeaweedFS; MinIO is AGPL). Lint, type-check and test jobs. `LICENSES.md` started; the Agent Server package is on the deny list.
**Done when:** `GET /health` passes in CI against the Compose stack; a dependency with an unlisted licence fails CI.

### T02 — Run record, hash-chained ledger, portal shell
`POST /runs` creates a run from a ticket payload and writes ledger events, each carrying the hash of the previous one in the same run (per-run chain, global anchor at run end). Portal lists runs.
**Done when:** a run created through the API appears in the portal; ledger rows reject update and delete at the database level; an export detects a tampered row.

### T03 — Walking-skeleton graph with approval and resume
All stages as placeholder nodes of the right kind. Postgres checkpointer. Approval interrupt with the four decisions through the API.
**Done when:** a run pauses at Intent approval, resumes on approve and reaches Deploy; "request changes", "send upstream" and "reject" each have a passing test.

### T04 — Executor contract, runner, sandbox jobs, stub harness
Contract types. Sandbox port with the Docker driver (rootless or socket proxy). `sandbox_job` and `side_effect` tables. The node starts or attaches to a job by idempotency key. The runner clones, runs the stub adapter, runs checks, writes `evidence.json` and the transcript, pushes the branch.
**Done when:** Build produces a branch in a fixture repository; killing the orchestrator mid-Build starts no second sandbox and the run completes; killing the runner mid-Build fails the job, cleans up and retries as a new attempt; the sandbox is non-root with a read-only root file system and holds no repository credential; an agent-written fake evidence file is ignored.

### T05 — Full lane on the stub: gates, retry ladder, budgets
Gates G1 and G3–G7 as code against stub fixtures. Retry ladder, failure-signature rule, per-stage and per-run budgets.
**Done when:** each gate has a passing and a failing test; the same failure twice returns the run to the previous stage; a low budget stops the run and escalates.

### T06 — Registry governance gate
Factory repository with `skills/`, `agents/` and `.ci/` (the `factory/` folder of the code repository until this ticket splits it out). Pipeline: schema check, static scan (prompt injection, secrets, undeclared tools or egress), conformance run on the stub, required approval from a harness engineer and a security reviewer, signed content digest on merge (cosign, key pair).
**Done when:** a planted malicious skill fails the scan; a clean entry merged without both approvals gets no signature; the API refuses to enable an unsigned or altered entry.

### T07 — Policy service and roles
Open Policy Agent with policies from the factory repo: risk class, approvals required, protected paths, egress, allowed executor assignments. OIDC sign-in and the five roles.
**Done when:** editing a policy file changes behaviour and the decision is in the ledger; an R3 keyword forces R3 and the run is refused; each role's permissions have tests.

## Slice 2 — Gateway, real agents, OpenCode

### T08 — GitHub and Jira adapters with idempotent writes
Forge port: clone, push branch, open pull request, read checks, all through the runner. Tracker port: read issue, comment, transition; intake by webhook or poll. Every write recorded in `side_effect` first.
**Done when:** contract tests pass against recorded fixtures and once against the real repository and Jira project; repeating any write with the same key produces no duplicate.

### T09 — Model gateway, Intent and Spec agents, hold-out isolation
Gateway behind the Models port with a conformance test (routing, fallback, budget stop, per-call usage). LiteLLM first; run the same test against Bifrost and agentgateway (`SPEC.md` §13). Intent and Spec agents on the direct-model executor with schema-validated output. Hold-outs written to object storage only.
**Done when:** changing a route changes the model with no code change; malformed model output is repaired once then fails the stage; acceptance tests compile and fail on current code; hold-outs are absent from the repository and the sandbox; every gateway call has a ledger event with tokens and cost; the conformance result for each candidate gateway is recorded.

### T10 — OpenCode adapter, executor assignment, capability registry
Read OpenCode's current documentation first. Adapter over the Agent Client Protocol, pointed at the gateway. Capability records for the stub and OpenCode, including what each model can read. Assignment resolution: run, project, workflow default. Validation at save and at run start.
**Done when:** a real ticket's Build stage completes on OpenCode with Ergo; the Spec agent moves from a direct model call to OpenCode and back with configuration only; an assignment the registry does not allow is refused with the reason; a ticket with an image attachment is rerouted or refused when its model reads text only; the model that answered each turn is recorded.

### T11 — Kit compiler and catalogue index
Compile signed registry entries into each harness's format at sandbox launch, static instructions first. Catalogue index for the portal. First content: the chosen Bootstrap subset.
**Done when:** an enabled skill appears, pinned by digest, in the OpenCode kit on the next run; an entry whose signature does not verify is left out and the run reports why.

### T12 — Runner checks on real builds, Review agent
Lint, types, tests and secret scan run by the runner after the harness exits. Review agent on a different model family; scope check against declared paths.
**Done when:** a planted lint error is corrected by the worker within budget; a planted secret blocks; a diff outside declared paths blocks; assigning Review and Build to the same model family is refused.

## Slice 3 — Kiro, CI and deploy, AWS cluster

### T13 — AWS landing: cluster, Helm, Kubernetes sandbox driver
Terraform for the cluster, database, registry, object store and secrets. Helm chart. Sandbox port's Kubernetes Job driver with a default-deny network policy. Argo CD installed.
**Done when:** the slice 1 exit passes against the deployed release; `terraform destroy` and re-apply reproduces it.

### T14 — Test and Deploy stages
Read CI checks. Run hold-outs in a fresh sandbox against the built commit. Open a config-repo pull request; read Argo CD sync; smoke check.
**Done when:** a planted hold-out failure blocks at G6 and returns scenario names only; an approved run ends with the demo application updated in the non-production namespace and the Jira issue transitioned with links.

### T15 — Kiro adapter with model check, presets
Read Kiro's current documentation first. Headless drive, then Agent Client Protocol. Kiro kit format and capability record. Guards: per-turn model check, runner-side timeout, no reliance on Kiro's own sandbox. `presets/aws.yaml` and `presets/sovereign-standin.yaml`.
**Done when:** a real ticket's Build stage completes on Kiro with Ergo in the cluster sandbox; a run in which Kiro answered with another model fails the stage; Kiro with a model outside its list is refused at save time; a mixed assignment (Spec direct, Build on Kiro, Review on OpenCode) completes a run; usage is recorded with its source.

### T16 — Conformance suite on every harness
The assertions in `ARCHITECTURE.md` §12, one command per harness, plus one mixed assignment.
**Done when:** the suite passes on the stub, OpenCode and Kiro.

## Slice 4 — Portal and soak

### T17 — Sign-in, branding, run view, approvals inbox
OIDC login. Name, logo and colours from `branding.yaml`. Live stage, gate, log and artefact stream. Inbox with the four decisions.
**Done when:** a run can be driven from start to finish in the portal with every action visible; a second branding file rebrands the portal with no code change.

### T18 — Backlog, start run, executor assignment
Backlog with computed risk class. Per-agent executor and model selection; apply a preset; invalid combinations greyed out with the reason.
**Done when:** a run is started from the backlog and its Build agent moved from Kiro to OpenCode in the portal, with no file edited.

### T19 — Audit and cost views
Per-run chain with export and chain check. Cost by run, stage and model, with harness-reported usage shown separately.
**Done when:** the export reconstructs ticket → intent → spec → hold-out digest → commits → pull request → gates → approver → deploy; gateway-metered cost matches gateway logs.

### T20 — Connectors, catalogue and projects: read-only, then editable
First: connector health, catalogue and project settings rendered from configuration. Then: connect Jira, GitHub and Argo CD, create a project, and enable catalogue entries in the portal.
**Done when:** a new project is connected and a signed skill enabled using only the portal.

### T21 — Demo application, seeded backlog, ten clean runs
Client-like citizen-services application with a clean baseline. Six to eight graded tickets. Reset script. Recorded fallback run.
**Done when:** the demo script in `SPEC.md` §9 passes ten times in a row from reset, including the live move from Kiro to OpenCode.

---

## After v1

Google preset (Antigravity adapter) · production deploy · marketplace publishing through the portal · governance of developers' own sessions · Azure DevOps and GitLab · Microsoft preset · tool / MCP gateway · credential-injecting egress proxy · air-gap install · external trace store · editors · KPI dashboard.

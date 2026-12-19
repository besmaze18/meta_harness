# Meta Harness — Specification, v1 (AWS stack first)

**Status:** Draft v0.3 · 17 Dec 2026 · Accelerator build (firm-specific; do not copy into the generic Playbook without generalising). v0.2 replaced fixed bundles with per-agent executor selection (§7). v0.3 applies an external review of v0.2: job-based crash recovery, hold-out isolation, a registry governance gate, Kiro and Ergo guards, a single-VM deployment target, and an open decision on the model gateway (§13).
**Pack:** `SPEC.md` (what it must do) · `ARCHITECTURE.md` (how it is built) · `TICKETS.md` (build order) · `CLAUDE.md` (rules for the coding agent).
**Supersedes for this build:** *Blueprint — Factory Control Plane on LangGraph* where they differ (name, partner services, marketplace, portal). Stage, gate and router definitions still come from *Blueprint — Software Factory as a Governed Workflow*.

Labels: **[Decided]** owner's decision, 15 Dec 2026 · **[Assume]** assumed, owner has not objected · **[Web]** vendor or secondary source, verify before coding against it · **[Rec]** design choice in this pack.

---

## 1. Purpose

A governed control plane and workflow engine that sits above any coding-agent harness and takes a tracker ticket to a deployed change, with gates, approvals and a full audit trail. It is an accelerator, white-labelled per client; the deployed instance is the client's, the core remains background IP **[Decided]**.

It exists for three reasons **[Decided]**: portability across stacks, sovereignty (on-premises or private IaaS), and one deployment that consumes models, connectors and data from several clouds.

## 2. Scope of v1

**In**

- Any agent in a workflow can be assigned any registered executor: a direct model call, or a coding harness with any model that harness accepts **[Decided, 17 Dec]**.
- Three harness adapters: a stub, OpenCode (first, because it accepts any model through the gateway) and Kiro (second).
- Models on Amazon Bedrock through the gateway, Amazon Ergo and Claude first. Hosted on AWS.
- Two presets, which are saved assignments and not constraints: AWS (Kiro with Ergo for Build) and Sovereign stand-in (OpenCode with Ergo from Bedrock, until sovereign hardware is available).
- Ticket to non-production deploy, feature work on one client-like application.
- Jira Cloud, GitHub, GitHub Actions (read), Argo CD.
- Portal with the nine modules in §6.
- Conformance suite passing on every registered harness.

**Deferred (priority 2)**

Google bundle (Antigravity, Gemini) · Microsoft bundle (Copilot CLI, Codex; spec-only, not in go-to-market) · Azure DevOps and GitLab connectors · production deploy · marketplace publishing through the portal (the review, test and security gate itself is in v1 as a git pipeline, FR-22) · agent, workflow and policy editors · governance of developers' own interactive sessions · air-gap install mode · tool / MCP gateway · external trace store · classifiers beyond risk class · learned routing · KPI dashboard.

Two cuts in that list are this pack's choice, not the owner's, and are open to challenge **[Rec]**: the tool / MCP gateway and the external trace store. In v1 the worker has shell, git and files only, and raw transcripts go to object storage.

## 3. Users and roles

| Role | Does |
|---|---|
| Developer | Picks a ticket, starts a run, watches it, responds to change requests |
| Approver | Approves intent, pull request and deploy in the inbox or where the packet was posted |
| Harness engineer | Maintains workflows, agents, skills, gates, bundles; reads failures and fixes the harness |
| Admin | Projects, connectors, users, branding |
| Viewer | Read-only: runs, audit, costs |

## 4. The run

One lane in v1. Risk class is computed and shown; R3 tickets are refused and routed to a person **[Rec]**. The Kind column shows each stage's default executor; any agent stage can be reassigned (§7).

| # | Stage | Kind | Output artefact | Gate | Human |
|---|---|---|---|---|---|
| 0 | Intake | rule + light model | Run record, risk class | R3 keyword or path forces R3 | Low confidence → triage |
| 1 | Intent | agent | `intent.md` | G1: schema complete, no open questions | **Approve (always)** |
| 2 | Spec | agent | `spec.md`, acceptance tests, hold-out tests | G3: tests compile and fail on current code; criteria map 1:1 to tests | Approve for R2 |
| 3 | Build | agent (default executor: coding harness in sandbox) | Branch, diff, `evidence.json`, raw transcript | G4: lint, types, tests, secret scan, all captured by the runner | — |
| 4 | Review | agent, different model family from Build | `review.json`, pull request | G5: no blocking finding; diff inside declared scope | **Approve PR (always)** |
| 5 | Test | pipeline + light model | `test-report.json` | G6: CI green including hold-outs | — |
| 6 | Deploy | pipeline | Config-repo PR, sync status, smoke result | G7: Argo CD synced, smoke green | **Approve deploy** |

Plan and Spec are merged in v1; they split again when R3 work is opened.

**Hold-out isolation.** Hold-out tests are written to object storage only, never to the repository or the working branch, and their digest is recorded in the ledger. The Build sandbox cannot read them. They run at stage 5 in a fresh sandbox against the built commit. When they fail, only the verdict and the names of the failing scenarios go back to Build, never the test source.

## 5. Functional requirements

Each is met when its acceptance check passes in CI or in the demo script (§9).

| ID | Requirement | Acceptance check |
|---|---|---|
| FR-01 | A run starts from a Jira issue chosen in the portal | Run record exists with tracker key, project, risk class |
| FR-02 | The workflow is a deterministic graph; a model never chooses the next stage | Graph edges read typed state and gate results only (code review + unit test on edge functions) |
| FR-03 | Runs are checkpointed and resume after the orchestrator is killed. Sandbox work runs as a job keyed by run, stage and attempt; a resumed node attaches to the existing job. Every connector write carries the same key | Kill the orchestrator mid-Build: no second sandbox starts, and no duplicate commit, pull request or tracker comment appears. Kill the runner mid-Build: the job fails, is cleaned up and retried as a new attempt |
| FR-04 | Human approval pauses a run and resumes it on decision: approve, request changes, send upstream, reject | All four paths covered by tests |
| FR-05 | Review packets are posted where the approver works (Jira comment, pull request) and in the inbox | Packet contains summary, artefact link, gate results, risk class, cost so far |
| FR-06 | Every agent runs through one executor contract; a harness executor runs in an isolated sandbox | The same contract drives a direct model call and the stub, OpenCode and Kiro adapters |
| FR-07 | Evidence is what the runner executed and captured | `evidence.json` produced with the agent's own claims ignored; tampering test fails the gate |
| FR-08 | Gates G1, G3–G7 run as code and block on failure | A planted defect is caught at G4 or G5; a planted failing hold-out is caught at G6 |
| FR-09 | Failed gates feed raw output back; retry ladder is evidence → fresh context → higher tier → human | Ladder exercised by test with the stub harness |
| FR-10 | The same failure signature twice returns the run to the previous stage | Test with a spec that cannot be satisfied |
| FR-11 | Each agent's executor (harness or direct model) and its model are set in configuration and in the portal, per workflow, project or run | Moving the Spec agent from a direct model call to a harness, and the Build agent from one harness to another, needs no code change |
| FR-12 | Every state transition, model call routed through the gateway, harness run, gate result and human decision is in an append-only, hash-chained ledger | Audit export for a run reconstructs ticket → intent → spec → hold-out digest → commits → PR → gates → approver → deploy, and verifies the chain |
| FR-13 | A capability registry states which models each harness accepts, how it reaches them, and what each model can read (text, images); an assignment it does not allow is refused with the reason | Kiro with a model outside its own list is refused at save time; OpenCode with any gateway model is accepted; a ticket with image attachments assigned to a text-only model is rerouted or refused with the reason |
| FR-14 | Skills and agents come from a git-backed registry; a project enables entries from the catalogue. Only entries with a signed digest can be enabled | Enabled skill appears in the kit, pinned by content digest; an unsigned or altered entry is refused |
| FR-15 | The kit (instructions, skills, hooks) is generated per harness from one source | Kiro and OpenCode kits built from the same registry entry |
| FR-16 | Policy decisions (risk class, approvals required, protected paths, sandbox egress) come from one policy engine | Changing a policy file changes behaviour; decision recorded in the ledger |
| FR-17 | Sign-in through OIDC; role-based access | Each role's permissions covered by tests |
| FR-18 | Cost per run by stage, split into gateway-metered and harness-reported | Cost view matches gateway logs for gateway-metered calls |
| FR-19 | Branding (name, logo, colours) from one configuration file | Rebrand with no code change |
| FR-20 | Per-stage and per-run budgets stop a run on exhaustion and escalate | Test with a low budget |
| FR-21 | A preset is a saved set of assignments that can be applied and then edited | Applying the AWS preset and changing one agent leaves a valid mixed assignment that completes a run |
| FR-22 | A change to the registry passes a governance gate before it can be signed: schema check, static scan (prompt injection, secrets, undeclared tools or egress), a conformance run on the stub, and approval by a harness engineer and a security reviewer | A planted malicious skill is rejected by the scan; a clean skill merged without both approvals gets no signature and cannot be enabled |
| FR-23 | The model that actually answered each turn is recorded and checked against the assignment | A harness run that silently used a different model fails the stage; Review and Build on the same model family is refused |
| FR-24 | The sandbox holds no repository credential; the runner clones before the harness starts and pushes after it exits | No forge token is present in the sandbox's environment or file system |
| FR-25 | Hold-out tests are isolated as described in §4 | The Build sandbox cannot list or read them; a G6 failure returns scenario names only |

## 6. Portal modules (v1)

| Module | Shows / does |
|---|---|
| Sign-in and branding | OIDC login; client name, logo, colours |
| Projects and connectors | Connect Jira, GitHub, Argo CD; health of each |
| Backlog | Issues from the tracker with computed risk class; start a run |
| Run view | Live stages, gate results, logs, artefacts, raw transcript; every action visible |
| Approvals inbox | Pending packets; four decisions |
| Marketplace catalogue | Browse skills and agents; enable per project (publishing is priority 2) |
| Audit view | Per-run chain; export |
| Cost view | Tokens and cost by run, stage, model; harness-reported usage shown separately |
| Executor assignment | Per agent: choose a direct model or a harness, and the model; apply a preset; combinations the registry does not allow are greyed out with the reason |

Build order inside the portal: run view, approvals inbox, backlog with start run, executor assignment, audit and cost come first and gate the demo. Connectors, catalogue and branding render read-only from configuration first and become editable last. All nine remain in v1 **[Decided]**; a pilot can start once the first group works.

## 7. Executors, capabilities and presets

Every agent in a workflow has an **executor**, chosen per workflow, per project or per run **[Decided, 17 Dec]**.

| Executor | What runs | Model choice |
|---|---|---|
| Direct model | Model calls through the gateway, no sandbox | Any model the gateway routes |
| Harness | A coding harness in a sandbox | Whatever that harness accepts |

The contract is the same for both: inputs, kit, an output artefact with a schema, limits. The workflow does not know which executor ran.

**Capability registry.** Each harness adapter declares what it can do, and every assignment is validated against it.

| Harness | Reaches models through | Models it accepts | Build order |
|---|---|---|---|
| Stub | none | none | 1 |
| OpenCode | Our gateway | Any gateway model | 2 |
| Kiro | Its own model service | Kiro's own list only **[Web]** | 3 |

Limits to state plainly:

- "Any model on any harness" is bounded by each vendor. Kiro cannot be pointed at a model outside its list, which is why it is not the first adapter.
- A harness executor on a non-coding stage (Intent, Spec, Review) is allowed, but it costs a sandbox start and more tokens than a direct model call. Direct model is the default there.
- A preset is a saved assignment, not a constraint. Mixed assignments are normal: for example Spec on Claude directly, Build on Kiro, Review on OpenCode with Ergo.

**The two presets in v1**

| | AWS | Sovereign stand-in |
|---|---|---|
| Coding harness | Kiro CLI | OpenCode |
| Build-stage model | Amazon Ergo, selected inside Kiro | Amazon Ergo on Bedrock through the gateway |
| Our agents' models | Bedrock through the gateway (Ergo; a Claude model for Review) | Same |
| Model access mode for Build | **Harness-native**: Kiro calls its own model service; our gateway is not in the path **[Decided]** | **Gateway** |
| What the gateway governs | Intent, Spec, Review, light-model calls | Everything |
| Label on slides | Alliance | "Same weights, your hardware" stand-in |

Consequences of harness-native access, to state plainly wherever the AWS bundle is described:

- Build-stage model calls on Kiro are governed by Kiro's own admin controls, the sandbox and the captured transcript, not by our router, budgets or logs.
- Ergo inside Kiro is a preview with inference in the US only **[Web]**. Ergo on Bedrock has no in-Region inference either; it is called through global or US cross-Region profiles **[Web]**. Neither path carries an in-Kingdom residency claim. A client that needs residency runs self-hosted weights or a model with in-Region inference. A client that needs one audit trail for every model call uses the gateway path. (v0.2 wrongly implied the gateway path solved residency for Ergo.)
- Kiro's unattended mode continues with a warning when it cannot set the requested model, and it can move a turn to a fallback model **[Web]**. The adapter checks the model that answered each turn and fails the stage on a mismatch (FR-23).
- Ergo reads text only and always reasons; reasoning effort can be lowered but not switched off **[Web]**. The registry records what each model can read, so a ticket with screenshots goes to a model that reads images or is refused with the reason.
- Kits put static instructions first and run-specific text last, so repeated calls can use the provider's prompt cache.

## 8. Non-functional requirements

| Area | Requirement |
|---|---|
| Stack | Open source, permissively licensed: MIT, Apache-2.0, BSD, PostgreSQL. No AI-specific partner services **[Decided]**. The orchestrator is our own service embedding the MIT `langgraph` library and its Postgres checkpointer, with no dependency on the Agent Server package or any hosted LangGraph product. The checkpoint saver is our own (the upstream Postgres saver needs an LGPL driver) |
| Infrastructure | A container runtime and Postgres are the only infrastructure dependencies, managed or self-run **[Decided]**; S3-compatible object storage for artefacts |
| Deployment | Two supported targets from the same images: Compose on one hardened Linux VM (pilot grade, single node) and a Helm chart on Kubernetes. One instance per client; projects inside it |
| Portability | Same stack on another cluster with configuration changes and bounded migration work, proven by the conformance suite **[Decided]** |
| Multi-cloud | One deployment may call models, connectors and data stores in other clouds **[Decided]** |
| Isolation | One work unit, one sandbox: non-root user, read-only root file system, writable workspace only, default-deny egress, no repository credential inside it |
| Durability | No lost or repeated side effects across an orchestrator restart |
| Supply chain | Images and the gateway pinned by digest; licence register kept current; proprietary harness binaries installed at image build from the vendor, never vendored |
| Observability | Raw transcripts and gateway logs retained; OpenTelemetry spans emitted |
| White-label | No upstream project names or logos in the user interface; product name from branding configuration |

## 9. v1 acceptance: the demo script

v1 is done when the owner can do this live, on AWS, ten times in a row:

1. Sign in to the branded portal. Open the demo project; Jira, GitHub and Argo CD show healthy.
2. Pick a feature ticket from the backlog; risk class is shown. Start a run with the **AWS preset** applied.
3. Intent is drafted and posted to Jira. Approve it.
4. Spec and acceptance tests appear; the tests are shown failing on current code.
5. Kiro builds in a sandbox with Ergo. Gates turn green in the run view; one gate fails once and the worker corrects it.
6. A pull request opens with evidence. The review agent, on a different model family, comments. Approve the PR.
7. CI and hold-out tests pass. A config-repo PR is merged; Argo CD syncs; the smoke check passes.
8. The Jira ticket transitions with links. The audit view shows the full chain; the cost view shows the run.
9. Reassign executors in the portal: move Build from Kiro to OpenCode with Ergo, and change the Review agent's model. Run the same ticket type to a pull request.

Subject: a small client-like citizen-services application (web front end, API, database) with a clean baseline and a seeded backlog **[Assume]**. End point: non-production **[Assume]**. No date is set; the build is planned in slices **[Assume]**.

## 10. What only the owner can supply

| # | Item | Blocks |
|---|---|---|
| P1 | AWS sandbox account: EKS, RDS for PostgreSQL, ECR, S3, Secrets Manager | AWS landing |
| P2 | Bedrock model access for `amazon.ergo-1.0` and one Claude model, in a chosen region | Any agent stage |
| P3 | Kiro paid or enterprise plan, an API key for headless use, and Ergo added to the approved model list | Kiro adapter |
| P4 | A new private GitHub repository for the code, one for the factory configuration, one for the demo application, and a GitHub App | Everything after the skeleton |
| P5 | A Jira Cloud site and API credentials | Intake |
| P6 | An export of the Bootstrap agents and skills chosen for v1 | Catalogue content |
| P7 | Legal confirmation of the background / foreground IP wording | Pitch material, not the build |

## 11. Facts to verify before coding against them

All **[Web]**, read 15 Dec 2026. The coding agent re-reads the vendor's current documentation first.

| Fact | Source |
|---|---|
| Kiro CLI runs headless with `kiro-cli chat --no-interactive`, authenticated by `KIRO_API_KEY`; API keys are on paid tiers; it also speaks the Agent Client Protocol | [Kiro headless mode](https://kiro.dev/blog/introducing-headless-mode/) · [innFactory profile](https://innfactory.ai/en/ai-harness/kiro/) · [Kiro CLI tutorial](https://kirotutorial.com/concepts/cli/) |
| Kiro documents no custom model endpoint; its models, open-weight ones included, are served by Kiro | [byoaik](https://www.byoaik.com/answers/does-kiro-support-your-own-api-key/) · [Kiro issue 9367](https://github.com/kirodotdev/Kiro/issues/9367) |
| Ergo in Kiro: preview, paid tiers, US inference only, an excluded model until an admin approves it | [Kiro available models](https://kiro.dev/docs/models/available-models/) · [Kiro features timeline](https://www.jpmti2016.com/articles/kiro-features-timeline) |
| Ergo on Bedrock: model ID `amazon.ergo-1.0`, inference profiles `us.` and `global.`; listed as compatible with Kiro, Codex and OpenCode, and with Claude Code through a LiteLLM proxy | [Bedrock model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-ergo-1-0.html) · [ppc.land](https://ppc.land/amazon-makes-its-1-1-trillion-parameter-ergo-model-free-to-download/) |
| Ergo weights: downloadable, commercial use under the Amazon Ergo Open-Weights License with an acceptable use policy; about 626 GB; an eight-GPU H200 or B300 class node to self-host | [DataCamp](https://www.datacamp.com/blog/amazon-ergo) · [vdf.ai](https://vdf.ai/blog/amazon-ergo/) |
| LangGraph library is MIT; the Agent Server package is Elastic License 2.0 and needs a licence key in production | See *Blueprint — Factory Control Plane on LangGraph* §3.1 |
| Kiro headless: warns and continues when it cannot set the requested model or activate its sandbox; an invalid timeout falls back silently; a fallback model can answer a turn and the transcript names it | [Kiro headless mode](https://kiro.dev/docs/cli/headless/) · [Kiro models](https://kiro.dev/docs/models/) |
| Ergo: text input only; reasoning cannot be switched off (effort low to max on Bedrock); cache reads priced at 3% of input; no in-Region inference on Bedrock | [Respan](https://www.respan.ai/articles/what-is-amazon-ergo) · [AI Crescent](https://www.ai-crescent.com/blog/amazon-ergo-explained) · [US Tech Automations](https://ustechautomations.com/resources/blog/amazon-ergo-known-problems-and-limits) |
| OpenCode runs as an Agent Client Protocol agent over stdin and stdout with `opencode acp` | [OpenCode ACP](https://opencode.ai/docs/cli/acp/) |
| Gateways: LiteLLM (MIT, open core), Bifrost (Apache-2.0, open core), agentgateway (Apache-2.0); what each keeps for a paid tier differs | [Geekflare](https://geekflare.com/open-source/llm-gateway/) · [TrueFoundry](https://www.truefoundry.com/blog/bifrost-vs-agentgateway-solo-io) |

## 12. Decision log (15 Dec 2026)

| Topic | Decision |
|---|---|
| Nature | Accelerator, not sold; white-labelled; instance is client IP, core is background IP |
| Layers | One meta harness; platform harness = Bootstrap plus ongoing additions |
| AI Core | Out of scope |
| Plays | AWS, Google, Sovereign (Dell, HPE; KSA variant on SITE, HUMAIN). Microsoft built later, absent from go-to-market |
| Partner labels | Alliance: AWS, Google, Dell, HPE. "Runs on": SITE, HUMAIN |
| Sovereign | On-premises or private IaaS; air gap optional; Chinese open-weight models stay in the line-up |
| Stack | Open source; partner AI services ignored; managed Kubernetes and Postgres acceptable |
| Multi-cloud | One deployment consuming from several clouds |
| Kiro | No model gateway in front of Kiro |
| Marketplace | Client-owned; developer publishing with review, QA and cyber cycles at priority 2 |
| Portal | Full portal; nine modules in v1 |
| Build order | AWS-hosted first; harness order is stub, OpenCode, Kiro |
| Executors (17 Dec) | Any agent can use any registered harness or a direct model, with any model that executor accepts. Bundles become presets |
| Review of v0.2 (17 Dec) | Adopted: sandbox jobs with idempotency keys, hold-out isolation, registry governance gate as a git pipeline, model-used check, capability modalities, single-VM Compose target, sandbox hardening, hash-chained ledger, four build slices. Changed from the review: no credential-injecting proxy (the runner does git instead). Not adopted: cutting the portal to four views (resequenced instead). Open: model gateway (§13) |
| Registry gate (17 Dec) | Moved from priority 2 into v1 as a git pipeline **[Rec, owner to confirm]**; publishing through the portal stays at priority 2 |
| Build start (17 Dec) | SeaweedFS for local object storage (MinIO is AGPL); cosign key-pair signing for the registry; per-run ledger hash chain with a global anchor; factory repository starts as a folder in the code repository. See `ARCHITECTURE.md` A15–A18 |
| Demo | Owner, live, client-like application, every log and action visible |

## 13. Open decision: the model gateway

The owner named LiteLLM. A review of v0.2 recommends replacing it. The gateway sits behind the Models port with a conformance test, so the choice can be made by test in slice 2 and changed later.

| | LiteLLM | Bifrost | agentgateway |
|---|---|---|---|
| Licence | MIT, with a commercial `enterprise/` directory | Apache-2.0, open core | Apache-2.0 |
| Strength | Widest provider coverage; most mature | Virtual keys and budgets in the open edition; can import a LiteLLM configuration | Also governs tool (MCP) and agent-to-agent traffic, which priority 2 needs |
| Weakness | Two compromised releases in 2026; Python | SSO in the paid edition | Budgets per key only in the standalone build; shared budgets and a consolidated cost view are paid |
| Matters to us? | Supply-chain history will be raised by client security teams | We own sign-in, roles and audit, so the paid SSO does not matter | One instance per client limits the impact of the paid features |

All rows **[Web]**; none was tested for this note. **[Rec]** Keep LiteLLM as the default for slice 2, pinned by digest from an internal mirror, and run the gateway conformance test against Bifrost and agentgateway in the same slice. Switch the default if either passes and the first client's security review prefers it.

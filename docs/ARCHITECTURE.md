# Meta Harness — Architecture, v1 (AWS stack first)

**Status:** Draft v0.4 · 17 Dec 2026 · Read with `SPEC.md`. Labels as in the spec. v0.2: executor and model are chosen per agent; bundles are presets. v0.3: sandbox jobs, hold-out isolation, registry gate, Kiro guards, single-VM target. v0.4: SeaweedFS for local object storage, cosign key-pair signing, per-run ledger chain, factory folder (A15–A18).

---

## 1. Shape

```
 Jira · GitHub · GitHub Actions · Argo CD                Approvers (Jira, PR, portal inbox)
        │ REST + webhooks                                        ▲ review packets
┌───────▼────────────────────────────────────────────────────────┴───────────────┐
│ META HARNESS  (Helm release in one namespace)                                   │
│  portal ── api ── orchestrator (LangGraph + Postgres checkpointer)              │
│                    Intake → Intent →H→ Spec → Build ⟲ → Review →H→ Test → Deploy →H │
│  registry (git) · policy (OPA) · ledger + checkpoints (Postgres) · artefacts (S3)│
└──────┬──────────────────────────────────────────┬──────────────────────────────┘
       │ our agents' model calls                  │ worker contract
   model gateway (LiteLLM)                    runner → sandbox (Kubernetes Job)
       │                                          ├ Kiro CLI      → Kiro model service (harness-native)
   Amazon Bedrock                                 ├ OpenCode      → model gateway → Bedrock
   (Ergo, Claude)                                 └ stub harness  (tests)
```

## 2. Services

| Service | Responsibility | Built on |
|---|---|---|
| `api` | REST API, webhooks, approvals, registry index, server-sent events for the run view | Python, FastAPI |
| `orchestrator` | Compiles workflow definitions to graphs; executes, checkpoints, interrupts, resumes | LangGraph library; our own checkpoint saver on asyncpg |
| `runner` | Owns sandbox jobs: clones the repository, creates the sandbox, generates the kit, drives the harness adapter, captures evidence and transcript, pushes the branch | Python; Docker or Kubernetes Jobs through the Sandbox port |
| `portal` | The nine modules in the spec | React, TypeScript |
| `gateway` | Keys, routing, fallback, budgets and logs for model calls it carries | LiteLLM by default, pinned by digest; replaceable behind the Models port (spec §13) |
| `policy` | Decisions for risk class, required approvals, protected paths, sandbox egress | Open Policy Agent |
| `postgres` | Ledger, checkpoints, projects, registry index, gateway logs | Postgres (RDS on AWS) |
| object store | Artefacts, evidence, raw transcripts | S3-compatible; SeaweedFS (Apache-2.0) in the Compose stack, S3 on AWS |
| `idp` | OIDC when the client has no provider | Keycloak (optional) |

`api` and `orchestrator` may ship as one process in v1; keep the module boundary.

## 3. Ports and adapters

Graphs and agents import ports only. Each adapter has a contract test.

| Port | v1 adapters | Later |
|---|---|---|
| Tracker | Jira Cloud | Jira Data Center, Azure DevOps |
| Forge | GitHub (GitHub App) | Azure Repos, GitLab |
| CI | GitHub Actions (read checks) | Azure Pipelines |
| Deploy | Argo CD (PR to config repo, read sync) | — |
| Harness | Stub, Kiro CLI, OpenCode | Antigravity, Copilot CLI, Codex, Claude Code |
| Sandbox | Local Docker, Kubernetes Job | — |
| Models | LiteLLM | — |
| Notifier | Tracker comment, PR comment, inbox | Chat tools |

## 4. Orchestration model

**Node kinds**

| Kind | Nature | Rule |
|---|---|---|
| `rule` | Deterministic | Pure function over typed state |
| `tool` | Deterministic | One connector call; idempotent, keyed by run and stage |
| `gate` | Deterministic | Returns pass / fail plus raw evidence |
| `agent` | Model or harness, schema-bound | Runs on its assigned executor (§5); output validated against a JSON schema before it enters state |
| `judge` | Model, advisory | Different model family from the producer; blocks only when paired with a gate |
| `agent` on a harness | Same node kind | The executor is a coding harness in a sandbox; nothing else about the node changes |
| `approval` | Human | Graph interrupt; resumes on a recorded decision; escalates on timeout, never auto-approves |

**Rules**

- Edges read typed state and gate results. Model text is data.
- Each stage writes artefacts keyed by `run_id`, stage and version, so a resumed run continues from the last passed gate.
- One fresh context per agent attempt; handoffs are files, not chat history.
- Workflow definitions are YAML in the factory repo, compiled at start-up; the running definition's commit is recorded on the run.
- Budgets (iterations, tokens, wall-clock, cost) are checked before each node.
- Checkpoints exist between nodes, not inside one. A node that needs a sandbox therefore does not run it inline: it asks the runner to start or attach to a job keyed by `hash(run_id, stage, attempt)` and waits. A restarted orchestrator attaches to the same job; the runner keeps the job alive on its own.
- Every connector write (branch push, pull request, tracker comment, config-repo change) carries that key and is recorded before it is sent. A repeated write is detected and skipped.

**Durability exit.** If long human waits or worker crashes expose limits in checkpoint-based resume, the engine moves under a durable workflow runtime. Idempotent nodes and artefact keys are what make that swap cheap.

## 5. Executor contract

Every agent node calls one contract. The executor is resolved from the assignment in this order: run override, project, workflow default, preset. A direct-model executor skips the sandbox and repository fields.

```yaml
# request
run_id: ...
agent: intent | spec | build | review | ...
idempotency_key: hash(run_id, stage, attempt)
executor: {kind: model | harness, harness: stub | opencode | kiro, mode: headless | acp}
output: {artefact, schema}
repo: {url, base_ref, branch}
inputs: [spec.md, acceptance tests]          # hold-out tests are never mounted
kit: {instructions, skills: [name@sha256], hooks}
model_access: harness_native | gateway
route: {tier, gateway_url, virtual_key}      # present only when model_access = gateway
limits: {iterations, tokens, wall_clock_s, cost}
permissions: {protected_paths: [...], egress: [...]}
# response
status: passed | failed | budget_exhausted | error
branch, commit_sha, diff_stats
evidence_uri          # commands and outputs the runner executed
transcript_uri        # raw
usage: {source: gateway | harness_reported | unknown, tokens, cost}
models_used: [...]    # the model that answered each turn, checked against the assignment
```

The runner, not the harness, runs the G4 checks and writes `evidence.json`. The runner also clones the repository before the harness starts and pushes the branch after it exits, so the sandbox holds no repository credential.

## 6. Harness adapters

| | Stub | Kiro CLI | OpenCode |
|---|---|---|---|
| Purpose | Deterministic tests, conformance baseline | AWS bundle | Sovereign bundle and stand-in |
| Drive | Scripted edits from a fixture | Headless first, Agent Client Protocol second **[Web]** | Headless or server mode; Agent Client Protocol **[Web]** |
| Auth | none | `KIRO_API_KEY` from a Kubernetes secret **[Web]** | Virtual key for the gateway |
| Model access | none | Harness-native | Gateway |
| Kit format | none | Steering files, skills, hooks in Kiro's layout | `AGENTS.md`, skills directory |
| Spec handoff | `spec.md` | `spec.md` mapped to Kiro's requirements / design / tasks triple | `spec.md` |
| Licence | ours | Proprietary; installed at image build from the vendor's installer in the client's registry | Open source |

Each adapter publishes a capability record: how it reaches models, which models it accepts, its kit format and drive modes. The API validates every assignment against these records, and the portal offers only valid combinations.

Build order is stub, OpenCode, Kiro. OpenCode accepts any gateway model, so it proves per-agent harness and model selection first; Kiro adds the vendor-bound case.

Exact file layouts, flags and output formats are read from each vendor's current documentation when the adapter is written. Agent Client Protocol permission requests go to the policy service and come back as allow, deny or an approval interrupt.

**Kiro guards [Web].** Kiro's unattended mode warns and continues when it cannot set the requested model or activate its own sandbox, falls back silently on an invalid timeout, and can move a turn to a fallback model. The adapter therefore reads the model named for each turn and fails the stage on a mismatch, never relies on Kiro's sandbox (ours is the container), and enforces wall-clock limits in the runner.

**Capability record fields.** Model access (gateway or harness-native), accepted models, drive modes, kit format, and for each model what it can read (text, images) and whether reasoning can be switched off.

## 7. Model access

| Caller | Path | Governed by |
|---|---|---|
| Intent, Spec, Review, light-model calls | `gateway` → Bedrock | Router table, budgets, gateway logs, ledger |
| OpenCode in the sandbox | `gateway` → Bedrock, run-scoped virtual key | Same |
| Kiro in the sandbox | Kiro's model service directly | Kiro admin controls, sandbox egress list, captured transcript; usage recorded as `harness_reported` or `unknown` |

**Default assignments in the two presets** (any cell can be changed per workflow, project or run)

| Tier | Use | AWS bundle | Sovereign stand-in |
|---|---|---|---|
| T1 | Classify, triage, summaries | Small Bedrock model | Same |
| T2 | Intent, Spec | Ergo on Bedrock | Same |
| T3 | Escalations | Largest approved Bedrock model | Same |
| Judge | Review | A Claude model on Bedrock (different family from Ergo) | Same |
| Build | Coding harness | Ergo inside Kiro | Ergo on Bedrock via gateway |

Model names live only in assignment tables and presets.

## 8. Data model (Postgres)

| Table | Holds |
|---|---|
| `project` | Name, connectors, default bundle, enabled registry entries |
| `run` | Tracker key, project, bundle, risk class, workflow commit, status, budgets |
| `stage_execution` | Run, stage, attempt, status, started / ended, model, usage |
| `artefact` | Run, stage, version, kind, digest, object-store URI |
| `gate_result` | Stage execution, gate, pass / fail, evidence URI |
| `approval` | Run, gate, packet URI, decision, actor, comment, timestamp |
| `ledger_event` | Append-only: every transition, model call, policy decision, connector side effect, human decision |
| `ledger_chain_head` | Each chain's recorded length and last hash; `sealed` once the run is anchored |
| `registry_entry` | Kind (skill, agent), name, version, digest, source commit, status |
| `policy_decision` | Input digest, policy version, result |
| `sandbox_job` | Idempotency key, run, stage, attempt, queue, status, request, response, sandbox reference, runner, heartbeat, started / ended (A20) |
| `side_effect` | Idempotency key, connector, operation, external reference, status |
| `model` | Name, provider, model id, endpoint, encrypted key, settings (A23, A26) |
| `model_key` | Model, scope (person, group, role), subject, note, encrypted key (A28) |
| `person` | Name they act under, full name, role, groups |
| `skill` | Name, description, guidance text |
| `agent` | Name, role, instructions, executor (model or harness), model, skills |
| `workflow`, `workflow_version` | The current definition and every saved version, by digest (A24) |
| `connector` | Name, kind, settings, encrypted credential, last check |
| `agent_output` | Run, stage, attempt, agent, assigned and answering model, prompt, answer, usage (A27) |

Checkpoints are stored by our own saver in the `checkpoint` and `checkpoint_write` tables (A19). `ledger_event` rows are never updated or deleted. The hash chain is per run: each row stores the hash of the previous row of the same run, so concurrent runs do not serialise on one chain and an export can prove a run's chain is intact. When a run ends, its final hash is written as an anchor row on a global chain (`run_id` null), which fixes the order of completed runs.

## 9. Repositories

**Code repository**

```
apps/api/            FastAPI service
apps/orchestrator/   graphs, node kinds, compiler
apps/runner/         sandbox, kit generator, harness adapters, evidence capture
apps/portal/         React portal
packages/ports/      port interfaces and contract tests
packages/adapters/   jira, github, actions, argocd
deploy/helm/         chart
deploy/compose/      local stack
deploy/terraform/    AWS landing for the sandbox account
conformance/         bundle conformance suite
docs/                SPEC, ARCHITECTURE, TICKETS
LICENSES.md          dependency licence register
```

**Factory repository** (the client's configuration; white-label content lives here)

```
workflows/   lane definitions
agents/      one YAML per agent: default executor and model, inputs, tools, skills, output schema, limits
gates/       checks and thresholds
policies/    Rego: risk class, approvals, protected paths, egress
router/      model routes and tiers
presets/     aws.yaml, sovereign-standin.yaml (saved assignments)
skills/      SKILL.md + scripts + tests (Bootstrap subset first)
.ci/         governance gate: schema, static scan, stub conformance, signing
CODEOWNERS   harness engineer and security reviewer required on skills/ and agents/
kit/         instruction template, hooks, per-harness generators
schemas/     artefact schemas
branding.yaml
```

## 10. AWS landing

| Need | AWS service | Note |
|---|---|---|
| Cluster | EKS | Any conformant Kubernetes elsewhere |
| Database | RDS for PostgreSQL | Self-run Postgres elsewhere |
| Images | ECR | Any registry |
| Artefacts | S3 | Any S3-compatible store |
| Secrets | Secrets Manager through the cluster's secret store integration | Any vault |
| Models | Bedrock, called through LiteLLM | The only AI service used |
| App delivery | Argo CD in-cluster | Same everywhere |

Deliberately unused: managed agent runtimes, managed tool gateways, managed agent identity and policy services **[Decided]**.

**Single-VM pilot.** The same images run under Compose on one hardened Linux VM with the Docker sandbox driver. The runner reaches Docker through a rootless daemon or a socket proxy with an allow-list, never the raw host socket. This is pilot grade: one node, no horizontal scale. Until the cluster exists, the Compose stack on one VM in the AWS account is the hosted environment.

Sandbox Jobs run in their own namespace with a default-deny NetworkPolicy. Egress is opened per bundle: the git host, the package mirror, and either the gateway (OpenCode) or Kiro's service endpoints (Kiro).

## 11. Security model

- Connector and model credentials stay in the control plane. A sandbox receives no repository credential: the runner clones and pushes. It receives a run-scoped, budget-capped gateway key, or the harness key where the vendor requires one.
- Sandboxes run as a non-root user with a read-only root file system, a writable workspace and default-deny egress.
- Only registry entries with a valid signature are compiled into a kit. Signatures are made with cosign using a key pair; the private key is held in the factory pipeline's secret store and the public key ships in the control plane's configuration. Keyless signing is not used because it needs an online transparency service that a sovereign install may not reach.
- Ticket text, PR comments and fetched pages are untrusted input: they reach agents as quoted data and never alter tools or permissions.
- Approvals bind to an exact commit SHA. The actor who pushed last cannot approve.
- Reviewer and builder use different model families and separate contexts.
- The only route to an environment is a reviewed PR to the config repo; the meta harness holds no cluster-admin credential for the target environment.
- Hold-out tests live in object storage only, never in the repository or a branch. They run in a fresh sandbox at the Test stage; on failure only the verdict and scenario names return to Build.
- Images, the gateway and harness versions are pinned by digest or exact version.
- Two database roles. The owner role runs migrations. The services connect as a runtime role that can insert and read `ledger_event` but not update, delete or truncate it, and cannot disable its triggers. Each chain's head is recorded in `ledger_chain_head`, and a finished run's head is anchored on the global chain, so an export also detects removed trailing rows.

Known weakness in v1: the Kiro key is one shared secret, not a per-run credential.

## 12. Conformance suite

`conformance/` runs a fixed set of scripted tickets against a bundle and asserts: every stage reached, each gate's pass and fail path, kill-and-resume, the four approval decisions, ledger completeness and chain, budget stop, kit digests and signatures, hold-out isolation, the model actually used, and no duplicate side effects after a kill. It runs on the stub in CI and on each real harness before release, including at least one mixed assignment. A harness is "supported" only when the suite passes on it.

## 13. Decisions

| # | Decision | Reason |
|---|---|---|
| A1 | LangGraph library inside our own API; no Agent Server | Licence; white-label |
| A2 | One executor contract; executor and model chosen per agent, with presets as saved assignments | Any harness and any model for any agent is the requirement |
| A3 | Model access is a declared capability of each harness: gateway or harness-native | Kiro accepts no custom endpoint; the registry makes that visible |
| A4 | Orchestrator-side integrations are plain API clients behind ports | Deterministic, testable |
| A5 | Runner captures evidence and runs G4 | Agent claims are not evidence |
| A6 | Registry is git; the portal reads an index | Client owns and maintains the catalogue |
| A7 | No tool / MCP gateway in v1 | Worker needs shell, git and files only for the demo scope |
| A8 | Raw transcripts in object storage; external trace store later | Fewer moving parts on demo day |
| A9 | Stub harness is a first-class adapter | Deterministic tests and the conformance baseline |
| A10 | Sandbox work is a job with an idempotency key, owned by the runner | Checkpoints do not cover work inside a node |
| A11 | The runner does git; no repository credential in the sandbox | Simpler than a credential-injecting proxy, and such a proxy cannot inject Kiro's key without intercepting TLS |
| A12 | Registry governance is a git pipeline with required reviewers and signing | Meets the assessment requirement in v1 without the portal publishing flow |
| A13 | Two deployment targets: Compose on one VM, Helm on Kubernetes | Some pilot environments offer only a Linux VM |
| A14 | The model gateway is replaceable behind the Models port | The choice is open (spec §13) |
| A15 | SeaweedFS is the S3-compatible store in the Compose stack | MinIO and Garage are AGPL, outside the permitted licences |
| A16 | Registry entries are signed with cosign and a held key pair, not keyless | Works without internet access |
| A17 | The ledger hash chain is per run, with a global anchor row at run end | One global chain would serialise every write |
| A19 | The Postgres checkpoint saver is our own, on asyncpg (owner, 18 Dec) | The upstream saver depends on psycopg, which is LGPL-3.0 |
| A20 | The `sandbox_job` table is the job queue. A runner process claims a queued job, keeps a heartbeat on it and stores the result; the orchestrator inserts the row (or finds it there) and waits. A job whose heartbeat stops is failed as an error and the stage runs again as a new attempt, three at most (19 Dec) | Postgres is already there, so no broker is needed; the job outlives the orchestrator because another process owns it |
| A21 | The harness sees a plain directory of files. The git data sits beside the workspace, on the runner's side, and the runner runs `git` with hooks off | Nothing the agent writes is executed by git, and no remote or credential exists inside the sandbox |
| A22 | Locally the runner reaches Docker through a socket proxy that allows container calls only, and sandboxes mount their job's directories as sub-paths of one named volume | The runner needs no host paths and no wider access to the daemon |
| A23 | Models, skills, agents, workflows and connectors are rows that people edit in the portal (the catalogue). The YAML in the factory repo seeds an empty catalogue and stays the reviewed source for a client's defaults. Each change appends `catalog.changed` to the ledger (19 Dec) | The owner sets up workflows and agents for any kind of work without a deploy; the ledger still shows who changed what the lane runs |
| A24 | A run keeps the workflow definition it started on. Saving a workflow adds a version; graphs are compiled per definition digest | Editing a workflow never changes a run that is already moving |
| A25 | Until the gateway service lands, the control plane calls models itself through four adapters behind one function: Anthropic, any OpenAI-compatible endpoint (which is also how a gateway plugs in), Bedrock and a stub. Every call appends `model.call` with the assigned and the answering model | Any model can be connected today; the gateway replaces the adapters without touching graphs (invariant 4) |
| A26 | Model keys and connector credentials are encrypted with `SECRETS_KEY` before they are stored, are never returned by the API, and are used only inside the control plane | Invariant 7: an agent, a sandbox and a browser never hold them |
| A27 | A model agent's answer is stored in `agent_output` by run, stage and attempt, and a resumed run reads it back in place of calling the model again | Invariant 6 |
| A28 | A model can hold extra keys for a person, a group or a role. A run records who started it, and each model call uses the narrowest key that fits that person (person, then group, then role, then the shared key). `model.call` records the scope used, never the key. Self-hosted servers and a LiteLLM proxy connect through the OpenAI-compatible adapter; a proxy's virtual keys are stored like any other key (19 Dec) | Spend and limits follow the team or person that asked for the work; keys still stay in the control plane (invariant 7). Until sign-in exists, the person is the name entered in the portal, so this allots keys and does not yet prove identity |
| A18 | Until T06 the factory repository is the `factory/` folder of the code repository | One repository to start; it is split out when the governance pipeline needs its own |

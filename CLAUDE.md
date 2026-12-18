# Meta Harness

A governed control plane above coding-agent harnesses: tracker ticket → gated workflow → deployed change, with a full ledger. White-labelled per client.

## Where things are

- `docs/SPEC.md` — read when deciding what a feature must do, whether something is in v1, or what "done" means.
- `docs/ARCHITECTURE.md` — read before adding a service, port, adapter, table, node kind or bundle.
- `docs/TICKETS.md` — read to choose the next slice. Work the lowest-numbered ticket whose blockers are closed; it is done when its "Done when" checks pass in CI.

## Invariants

1. **Deterministic control flow.** Graph edges read typed state and gate results. Model output enters state only after schema validation.
2. **Evidence is captured.** Gate evidence is the commands and outputs the runner executed. Files the agent writes about its own work are inputs to review, not evidence.
3. **Ports first.** Graphs and agents import port interfaces. Each external system gets an adapter and a contract test.
4. **Executors are configuration.** Any agent runs on any registered harness or a direct model call, with any model that executor's capability record allows. A new harness or model arrives as an adapter plus YAML; graphs stay unchanged. Presets are saved assignments.
5. **Ledger everything.** Each state transition, gateway model call, policy decision, connector side effect and human decision appends a `ledger_event`. The table is append-only.
6. **Idempotent stages.** Artefacts are keyed by run, stage and version; a resumed run repeats no side effect.
7. **Credentials stay in the control plane.** The runner clones before the harness starts and pushes after it exits. A sandbox receives a run-scoped gateway key, or the harness key where the vendor requires one, and nothing else.
8. **Stub harness in every test.** A slice ships with a test that drives it through the stub adapter.
9. **Permissive licences only.** MIT, Apache-2.0, BSD, PostgreSQL. Add each new dependency to `LICENSES.md`. AGPL services are out too, so local object storage is SeaweedFS, not MinIO. Proprietary harness binaries are installed at image build from the vendor's installer. From LangGraph, import the `langgraph` library and its checkpoint interface only; the Postgres checkpoint saver is our own, on asyncpg, because the upstream one needs an LGPL driver.
10. **White-label.** Product name, logo and colours come from `branding.yaml`; interface strings name no upstream project.
11. **Sandbox work is a job.** A node starts or attaches to a job by idempotency key and waits. Record each connector write in `side_effect` before sending it.
12. **Hold-outs live in object storage.** They reach a sandbox only at the Test stage; a failure returns scenario names.
13. **Signed entries only.** A kit is compiled from registry entries whose signature verifies.
14. **Trust the transcript for the model.** Record the model that answered each turn and fail the stage when it differs from the assignment.

## Fast-moving dependencies

LangGraph, LiteLLM, Kiro CLI, OpenCode and the Agent Client Protocol change monthly. Read the current documentation for the installed version before writing code against any of them, and record the version you verified in the adapter's docstring.

## Vocabulary

run · stage · gate · evidence · ledger · executor · preset · capability record · kit · port · adapter · executor contract · stub harness · factory repo. Definitions are in `docs/ARCHITECTURE.md`; use these words in code and commits.

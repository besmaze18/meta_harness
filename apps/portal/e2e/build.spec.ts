import { expect, test } from "@playwright/test";

const unique = (prefix: string) => `${prefix} ${Date.now()}${Math.floor(Math.random() * 1000)}`;

test("a person creates an agent with a model and a skill", async ({ page }) => {
  const title = unique("Data engineer");
  await page.goto("/#/agents");
  await page.getByRole("button", { name: "New agent" }).click();
  const editor = page.getByTestId("agent-editor");
  await editor.getByLabel("Name").fill(title);
  await editor.getByLabel(/^Role/).fill("You build and test data pipelines.");
  await editor.getByLabel(/^Instructions/).fill("Describe the pipeline change and its tests.");
  await editor.getByRole("combobox", { name: "Model" }).selectOption({ index: 1 });
  await editor.getByRole("checkbox").first().check();
  await editor.getByRole("button", { name: "Save agent" }).click();
  await expect(editor.getByRole("status")).toHaveText("Saved.");

  const row = page.getByTestId("picklist").getByRole("button", { name: new RegExp(title) });
  await expect(row).toContainText("You build and test data pipelines.");
  await page.reload();
  await row.click();
  await expect(page.getByTestId("agent-editor").getByText("1 selected")).toBeVisible();
});

test("a person builds a workflow, runs it, and reads what the agent produced", async ({ page }) => {
  const title = unique("Pipeline change");
  await page.goto("/#/workflows");
  await page.getByRole("link", { name: "New workflow" }).click();
  await page.getByLabel("Workflow name").fill(title);

  // The starter has two stages. Put an agent on the second, then add a third.
  const inspector = page.getByTestId("inspector");
  await inspector.getByLabel("Stage name").fill("Analyse");
  await inspector.getByRole("combobox", { name: "Agent" }).selectOption({ label: "Business Analyst" });
  await page.getByRole("button", { name: "Add a stage after Analyse" }).click();
  await inspector.getByLabel("Stage name").fill("Plan tests");
  await inspector.getByRole("combobox", { name: "Agent" }).selectOption({ label: "QA Engineer" });
  await inspector.getByLabel("Approval by a person").selectOption("always");
  await expect(page.locator(".canvas .stage")).toHaveCount(3);

  await page.getByRole("button", { name: "Save workflow" }).click();
  await expect(page.getByText("Saved. New runs use this version.")).toBeVisible();

  await page.goto("/#/workflows");
  const entry = page.getByTestId("workflow-list").locator("li", { hasText: title });
  await expect(entry).toContainText("Plan tests");
  await entry.getByRole("button", { name: "Start a run" }).click();
  const dialog = page.getByRole("dialog", { name: "Start a run" });
  await dialog.getByLabel("Ticket key").fill(`WF-${Date.now()}`);
  await dialog.getByLabel("Title").fill("Add a nightly export");
  await dialog.getByRole("button", { name: "Start run" }).click();

  await expect(page.getByRole("heading", { level: 1, name: "Add a nightly export" })).toBeVisible();
  const approval = page.getByTestId("approval");
  await expect(approval).toContainText("Analyse needs your decision");
  const work = page.getByTestId("agent-work");
  await expect(work).toContainText("Analyse, attempt 1");
  await work.getByText("Analyse, attempt 1").click();
  await expect(work).toContainText("You are Business Analyst.");

  await approval.getByLabel("Your name").fill("dana@example.test");
  await approval.getByRole("button", { name: "Approve" }).click();
  await expect(approval).toContainText("Plan tests needs your decision");
  await approval.getByRole("button", { name: "Approve" }).click();
  await expect(page.locator(".page-head .pill")).toHaveText("Completed");
});

test("a model is added to the catalogue and answers a test call", async ({ page }) => {
  const title = unique("Trial model");
  await page.goto("/#/models");
  await page.getByRole("button", { name: "Connect a model" }).click();
  const editor = page.getByTestId("model-editor");
  await editor.getByText("Stub", { exact: true }).click();
  await editor.getByLabel("Name").fill(title);
  await editor.getByLabel("Model id").fill("stub-trial");
  await editor.getByRole("button", { name: "Save and test" }).click();
  await expect(page.getByTestId("model-test")).toContainText("It answered");
  await expect(page.getByTestId("picklist")).toContainText(title);
});

test("a connector is saved without showing its credential again", async ({ page }) => {
  const title = unique("Delivery channel");
  await page.goto("/#/connectors");
  await page.getByRole("button", { name: "Add a connector" }).click();
  const editor = page.getByTestId("connector-editor");
  await editor.getByText("Slack", { exact: true }).click();
  await editor.getByRole("textbox", { name: "Name" }).fill(title);
  await editor.getByRole("textbox", { name: "Channel" }).fill("#delivery");
  await editor.getByLabel("Bot token or incoming webhook address").fill("xoxb-not-a-real-token");
  // No notices from this test: nothing here should call the outside system.
  await editor.getByLabel(/Post when a run is waiting/).uncheck();
  await editor.getByRole("button", { name: "Save connector" }).click();

  const row = page.getByTestId("picklist").getByRole("button", { name: new RegExp(title) });
  await expect(row).toContainText("not tested");
  await page.reload();
  await row.click();
  const secret = page.getByTestId("connector-editor").getByLabel("Bot token or incoming webhook address");
  await expect(secret).toHaveValue("");
  await expect(secret).toHaveAttribute("placeholder", /One is stored/);
});

test("the logs can be narrowed to one run and show the full record", async ({ page, request }) => {
  const key = `LOG-${Date.now()}`;
  const created = await request.post("/api/runs", {
    data: { tracker_key: key, project: "demo", title: "Log me", ticket: {} },
  });
  const run = (await created.json()) as { id: string };

  await page.goto(`/#/runs/${run.id}`);
  await expect(page.getByTestId("approval")).toBeVisible();
  await page.getByRole("link", { name: "Open in logs" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Logs" })).toBeVisible();

  const table = page.getByTestId("log-table");
  await expect(table.locator(".log-row").first()).toContainText(key);
  await page.getByLabel("Kind").selectOption("gate.");
  await expect(table.locator(".log-row")).toHaveCount(2);
  await table.locator(".log-row", { hasText: "Intent gate G1 passed" }).click();
  await expect(page.getByTestId("log-payload")).toContainText('"gate": "G1"');

  await page.getByLabel("Search").fill("no such text anywhere");
  await expect(table).toContainText("Nothing matches");
});

test("a self-hosted model gets a key for a group, and a member's runs use it", async ({ page }) => {
  const stamp = `${Date.now()}${Math.floor(Math.random() * 1000)}`;
  const person = `dana-${stamp}@example.test`;
  const group = `payments-${stamp}`;

  await page.goto("/#/people");
  await page.getByRole("button", { name: "Add a person" }).click();
  const who = page.getByTestId("person-editor");
  await who.getByLabel("Acts as").fill(person);
  await who.getByLabel("Role").fill("developer");
  await who.getByLabel(/^Groups/).fill(group);
  await who.getByRole("button", { name: "Save person" }).click();
  await expect(who.getByRole("status")).toHaveText("Saved.");

  await page.goto("/#/models");
  await page.getByRole("button", { name: "Connect a model" }).click();
  const editor = page.getByTestId("model-editor");
  await editor.getByRole("button", { name: /^vLLM/ }).click();
  await editor.getByLabel("Name").fill(`Open model ${stamp}`);
  // Nothing listens here, so the test stays on this machine.
  await editor.getByLabel("Endpoint address").fill("http://127.0.0.1:9/v1");
  await editor.getByLabel("Model id").fill("open-model-1");
  await editor.getByRole("button", { name: "Save model" }).click();
  await expect(page.getByTestId("picklist")).toContainText("no key needed");

  const keys = page.getByTestId("model-keys");
  await keys.getByLabel("Held for a").selectOption("group");
  await keys.getByLabel("Named").fill(group);
  await keys.getByLabel("Key", { exact: true }).fill("sk-team-key");
  await keys.getByRole("button", { name: "Add key" }).click();
  await expect(keys.getByRole("row", { name: new RegExp(group) })).toBeVisible();
  await expect(keys.getByLabel("Key", { exact: true })).toHaveValue("");
  await expect(page.getByTestId("picklist")).toContainText("1 scoped key");

  await keys.getByLabel("Check which key a person's runs use").fill(person);
  await keys.getByRole("button", { name: "Call the model as them" }).click();
  await expect(page.getByTestId("key-try-result")).toContainText(`using the key for group ${group}`);

  await keys.getByLabel("Check which key a person's runs use").fill("someone-else@example.test");
  await keys.getByRole("button", { name: "Call the model as them" }).click();
  await expect(page.getByTestId("key-try-result")).toContainText("using the shared key");
});

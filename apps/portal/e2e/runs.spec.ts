import { type Page, expect, test } from "@playwright/test";

const unique = (prefix: string) => `${prefix}-${Date.now()}-${Math.floor(Math.random() * 1000)}`;

async function startRunFromThePortal(page: Page, key: string, title: string, risk = "R1") {
  await page.goto("/");
  await page.getByRole("button", { name: "Start a run" }).click();
  const dialog = page.getByRole("dialog", { name: "Start a run" });
  await dialog.getByLabel("Ticket key").fill(key);
  await dialog.getByLabel("Title").fill(title);
  await dialog.getByLabel("Risk class").selectOption(risk);
  await dialog.getByRole("button", { name: "Start run" }).click();
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
}

const stage = (page: Page, id: string) => page.locator(`.stage[data-stage="${id}"]`);

// T02: a run created through the API appears in the portal.
test("a run created through the API appears in the portal", async ({ page, request }) => {
  const key = unique("API");
  const created = await request.post("/api/runs", {
    data: { tracker_key: key, project: "demo", title: "Renewal reminder", ticket: {} },
  });
  expect(created.status()).toBe(201);
  const run = (await created.json()) as { id: string };

  await page.goto("/");
  const row = page.locator(`tr[data-run-id="${run.id}"]`);
  await expect(row).toContainText(key);
  await expect(row).toContainText("Renewal reminder");
  await expect(row).toContainText("Awaiting approval", { timeout: 15_000 });
  await row.click();
  await expect(page.getByRole("heading", { level: 1, name: "Renewal reminder" })).toBeVisible();
});

test("a person starts a run in the portal and approves it through to completion", async ({
  page,
}) => {
  await startRunFromThePortal(page, unique("UI"), "Permit expiry reminder");

  // The run pauses at the intent approval.
  const approval = page.getByTestId("approval");
  await expect(approval).toContainText("Intent needs your decision");
  await expect(stage(page, "intake")).toHaveAttribute("data-state", "done");
  await expect(stage(page, "intent")).toHaveAttribute("data-state", "waiting");
  await expect(stage(page, "intent")).toContainText("G1 passed");

  await approval.getByLabel("Your name").fill("dana@example.test");
  await approval.getByRole("button", { name: "Approve" }).click();
  await expect(approval).toContainText("Review needs your decision");
  await expect(stage(page, "build")).toHaveAttribute("data-state", "done");
  await expect(stage(page, "build")).toContainText("G4 passed");
  // Build ran in a sandbox: the runner pushed a branch and the portal shows it.
  const build = page.getByTestId("build-result");
  await expect(build).toContainText("Passed");
  await expect(build).toContainText("run/ui-");
  await expect(page.getByTestId("activity")).toContainText("pushed");

  await approval.getByRole("button", { name: "Approve" }).click();
  await expect(approval).toContainText("Deploy needs your decision");
  await approval.getByRole("button", { name: "Approve" }).click();

  await expect(page.locator(".page-head .pill")).toHaveText("Completed");
  await expect(approval).toBeHidden();
  await expect(stage(page, "deploy")).toHaveAttribute("data-state", "done");
  const ledger = page.getByTestId("ledger");
  await expect(ledger).toContainText("Chain intact");
  await expect(ledger).toContainText("Yes, sealed at");
  await expect(page.getByTestId("activity")).toContainText("Deploy: Approved by dana@example.test");
});

test("asking for changes needs a comment and reruns the stage", async ({ page }) => {
  await startRunFromThePortal(page, unique("UI"), "Change me");
  const approval = page.getByTestId("approval");
  await approval.getByLabel("Your name").fill("dana@example.test");

  await approval.getByRole("button", { name: "Request changes" }).click();
  await expect(approval.getByRole("alert")).toContainText("Say why");
  await expect(stage(page, "intent")).not.toContainText("attempt 2");

  await approval.getByLabel("Comment").fill("Name the user group.");
  await approval.getByRole("button", { name: "Request changes" }).click();
  await expect(stage(page, "intent")).toContainText("attempt 2");
  await expect(page.getByTestId("activity")).toContainText(
    'Intent started (attempt 2), with feedback: "Name the user group."',
  );
  await expect(approval).toContainText("Intent needs your decision");
});

test("a decision without a name is not sent", async ({ page }) => {
  await startRunFromThePortal(page, unique("UI"), "Who are you");
  const approval = page.getByTestId("approval");
  await approval.getByRole("button", { name: "Approve" }).click();
  await expect(approval.getByRole("alert")).toContainText("Enter your name");
  await expect(stage(page, "intent")).toHaveAttribute("data-state", "waiting");
});

test("an R2 run also stops for spec approval, and reject ends it", async ({ page }) => {
  await startRunFromThePortal(page, unique("UI"), "Risky change", "R2");
  const approval = page.getByTestId("approval");
  await approval.getByLabel("Your name").fill("dana@example.test");
  await approval.getByRole("button", { name: "Approve" }).click();
  await expect(approval).toContainText("Spec needs your decision");

  await approval.getByLabel("Comment").fill("Out of scope.");
  await approval.getByRole("button", { name: "Reject" }).click();
  await expect(page.locator(".page-head .pill")).toHaveText("Rejected");
  await expect(stage(page, "spec")).toHaveAttribute("data-state", "stopped");
  await expect(stage(page, "build")).toHaveAttribute("data-state", "pending");
});

test("the approvals inbox lists waiting runs and takes a decision", async ({ page }) => {
  const title = `Inbox ${unique("item")}`;
  await startRunFromThePortal(page, unique("UI"), title);
  await expect(page.getByTestId("approval")).toBeVisible();

  await page.getByRole("link", { name: /Approvals/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Approvals" })).toBeVisible();
  const card = page.locator(".inbox > li", { hasText: title });
  await expect(card).toContainText("Intent · attempt 1");

  await page.getByLabel("Acting as").fill("sam@example.test");
  await card.getByRole("button", { name: "Approve" }).click();
  // It moves on to the next approval of the same run.
  await expect(card).toContainText("Review · attempt 1");
});

test("starting a run without a ticket key shows the error by the field", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Start a run" }).click();
  const dialog = page.getByRole("dialog", { name: "Start a run" });
  await dialog.getByRole("button", { name: "Start run" }).click();
  await expect(dialog.getByText("Enter the ticket key")).toBeVisible();
  await expect(dialog.getByText("Enter a short title")).toBeVisible();
  await expect(dialog).toBeVisible();
});

test("the product name comes from branding, not from the code", async ({ page, request }) => {
  const branding = (await (await request.get("/api/branding")).json()) as { name: string };
  await page.goto("/");
  await expect(page.getByTestId("product-name")).toHaveText(branding.name);
  await expect(page).toHaveTitle(branding.name);
});

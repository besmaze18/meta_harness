import { expect, test } from "@playwright/test";

// T02: a run created through the API appears in the portal.
test("a run created through the API appears in the portal", async ({ page, request }) => {
  const key = `E2E-${Date.now()}`;
  const created = await request.post("/api/runs", {
    data: { tracker_key: key, project: "demo", title: "Renewal reminder", ticket: {} },
  });
  expect(created.status()).toBe(201);
  const run = (await created.json()) as { id: string };

  await page.goto("/");
  const row = page.locator(`tr[data-run-id="${run.id}"]`);
  await expect(row).toBeVisible();
  await expect(row).toContainText(key);
  await expect(row).toContainText("Renewal reminder");
});

// T03: the run starts, and the portal shows it paused at the first approval.
test("a started run is shown waiting for approval at the intent stage", async ({
  page,
  request,
}) => {
  const created = await request.post("/api/runs", {
    data: { tracker_key: `E2E-${Date.now()}`, project: "demo", title: "Pause me", ticket: {} },
  });
  const run = (await created.json()) as { id: string };

  await page.goto("/");
  const row = page.locator(`tr[data-run-id="${run.id}"]`);
  await expect(row).toContainText("Awaiting approval", { timeout: 15_000 });
  await expect(row).toContainText("Intent");

  const packet = await request.get(`/api/runs/${run.id}/approval`);
  const { approval_id } = (await packet.json()) as { approval_id: string };
  const decided = await request.post(`/api/runs/${run.id}/approval`, {
    data: { approval_id, decision: "reject", actor: "e2e", comment: "Test run." },
  });
  expect(decided.status()).toBe(202);
  await expect(row).toContainText("Rejected", { timeout: 15_000 });
});

test("the product name comes from branding, not from the code", async ({ page, request }) => {
  const branding = (await (await request.get("/api/branding")).json()) as { name: string };
  await page.goto("/");
  await expect(page.getByTestId("product-name")).toHaveText(branding.name);
  await expect(page).toHaveTitle(branding.name);
});

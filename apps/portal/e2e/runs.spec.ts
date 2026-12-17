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
  await expect(row).toContainText("created");
});

test("the product name comes from branding, not from the code", async ({ page, request }) => {
  const branding = (await (await request.get("/api/branding")).json()) as { name: string };
  await page.goto("/");
  await expect(page.getByTestId("product-name")).toHaveText(branding.name);
  await expect(page).toHaveTitle(branding.name);
});

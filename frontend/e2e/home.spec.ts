import { expect, test } from "@playwright/test";

/**
 * Home (B1): the first impression is real data - live stat chips
 * from /api/v1/index/stats, working autocomplete, and example
 * queries that land on real results.
 */

test("home shows live index stats from the real API", async ({ page }) => {
  await page.goto("/");
  const stats = page.getByLabel("Live index statistics");
  await expect(stats).toBeVisible();
  // The fixture corpus has exactly 28 documents / 1 segment: these
  // numbers can only appear if the UI really called the API.
  await expect(stats.getByText("28", { exact: true })).toBeVisible();
  await expect(stats.getByText("DOCUMENTS")).toBeVisible();
  await expect(stats.getByText("SEGMENTS")).toBeVisible();
});

test("autocomplete offers real vocabulary completions", async ({ page }) => {
  await page.goto("/");
  const input = page.getByLabel("Search query");
  await input.fill("observ");
  const listbox = page.getByRole("listbox", { name: "Search suggestions" });
  await expect(listbox).toBeVisible();
  await expect(listbox.getByText("observatori")).toBeVisible();
});

test("example query navigates to real results", async ({ page }) => {
  await page.goto("/");
  await page
    .getByRole("link", { name: /BM25 relevance ranking/ })
    .click();
  await expect(page).toHaveURL(/\/search\?q=telescope/);
  await expect(
    page.getByRole("heading", { name: "Telescope Shaped Keyholes" }),
  ).toBeVisible();
});

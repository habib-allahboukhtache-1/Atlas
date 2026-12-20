import { expect, test } from "@playwright/test";

/**
 * Results (B2): searching, filtering before ranking (ADR 016),
 * the X-ray breakdown, and the typo-undo flow - all against real
 * fixture-corpus responses.
 */

test("search shows real ranked results with highlights", async ({ page }) => {
  await page.goto("/search?q=telescope");
  await expect(page.getByText("5 results")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Telescope Shaped Keyholes" }),
  ).toBeVisible();
  // Snippet highlights are real <mark> elements from API ranges.
  await expect(page.locator("mark").first()).toBeVisible();
  await expect(page.locator("mark").first()).toHaveText(/telescope/i);
});

test("domain filter narrows before ranking", async ({ page }) => {
  await page.goto("/search?q=telescope");
  await expect(page.getByText("5 results")).toBeVisible();
  // Fixture documents live on hosts fixture-01..fixture-28; the
  // Radio Telescope Array document is fixture-02.
  await page.getByText("Filters", { exact: true }).click();
  await page.getByLabel(/Domain/).fill("fixture-02");
  await page.getByRole("button", { name: "Apply filters" }).click();
  await expect(page.getByText("1 result")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Radio Telescope Array" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Telescope Shaped Keyholes" }),
  ).toHaveCount(0);
});

test("mode selector re-ranks with a different method", async ({ page }) => {
  await page.goto("/search?q=telescope&method=bm25");
  await page.getByRole("link", { name: "TF-IDF" }).click();
  await expect(page).toHaveURL(/method=tfidf/);
  await expect(page.getByText("5 results")).toBeVisible();
});

test("X-ray expands the real score breakdown", async ({ page }) => {
  await page.goto("/search?q=telescope");
  await expect(
    page.getByRole("heading", { name: "Telescope Shaped Keyholes" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "X-ray: why this rank?" }).first().click();
  const breakdown = page.getByRole("region", {
    name: "Score breakdown for Telescope Shaped Keyholes",
  });
  await expect(breakdown).toBeVisible();
  // The components must sum to the card's score: 2.4288 + 0.5000.
  await expect(breakdown.getByText("telescop@body")).toBeVisible();
  await expect(breakdown.getByText("tf=2 df=5 weight=1")).toBeVisible();
  await expect(breakdown.getByText("title_match")).toBeVisible();
});

test("typo correction offers an honest undo", async ({ page }) => {
  await page.goto("/search?q=observatry");
  await expect(page.getByText("Showing results for")).toBeVisible();
  await expect(page.getByText("observatori", { exact: true })).toBeVisible();
  await page
    .getByRole("link", { name: "search instead for observatry" })
    .click();
  // The undo searches the raw misspelling: honest zero results.
  await expect(page.getByText("0 results")).toBeVisible();
  await expect(page.getByText("No results for")).toBeVisible();
});

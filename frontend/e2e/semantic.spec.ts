import { expect, test } from "@playwright/test";

/**
 * Phase 7 modes (F3): switching to semantic methods re-runs the real
 * query and shows the measured stage strip; the Compare view draws
 * connecting lines between shared documents and badges only-in-one
 * documents. Needs the sample backend with the semantic extra (the
 * playwright config starts it; models must be cached or downloadable).
 */

test("mode switching: hybrid renders results with measured stages", async ({ page }) => {
  await page.goto("/search?q=telescope");
  await expect(page.getByText("5 results")).toBeVisible();

  await page.getByRole("link", { name: "Hybrid", exact: true }).click();
  await expect(page).toHaveURL(/method=hybrid/);
  await expect(
    page.getByRole("heading", { name: "Telescope Shaped Keyholes" }),
  ).toBeVisible();

  // Real stage timings from the API (lexical + semantic + fusion).
  const stages = page.getByLabel("Measured pipeline stages");
  await expect(stages).toBeVisible();
  await expect(stages).toContainText("retrieving (BM25)");
  await expect(stages).toContainText("embedding + vector");
  await expect(stages).toContainText("fusing");
});

test("mode switching: hybrid + rerank adds the reranking stage", async ({ page }) => {
  await page.goto("/search?q=telescope&method=hybrid");
  await page.getByRole("link", { name: "Hybrid + Rerank" }).click();
  await expect(page).toHaveURL(/method=hybrid_rerank/);
  const stages = page.getByLabel("Measured pipeline stages");
  await expect(stages).toContainText("reranking");
});

test("compare view: lines join shared docs, badges mark exclusives", async ({ page }) => {
  await page.goto("/compare?q=telescope&methods=bm25,hybrid");
  await expect(page.getByRole("heading", { name: /BM25 \(lexical\)/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Hybrid \(RRF\)/ })).toBeVisible();

  // Invariants computed from the rendered DOM itself:
  const docIdsPerCol: string[][] = await page.evaluate(() =>
    Array.from(document.querySelectorAll("section[data-col]")).map((col) =>
      Array.from(col.querySelectorAll("[data-doc]")).map(
        (el) => (el as HTMLElement).dataset.doc ?? "",
      ),
    ),
  );
  expect(docIdsPerCol.length).toBe(2);
  const shared = docIdsPerCol[0]!.filter((id) => docIdsPerCol[1]!.includes(id));
  expect(shared.length).toBeGreaterThan(0);

  // Every shared doc gets exactly one connecting path.
  await expect
    .poll(async () =>
      page.locator("path[data-connection]").count(),
    )
    .toBe(shared.length);

  // A badge exists exactly for docs in a single column.
  const union = new Set(docIdsPerCol.flat());
  const exclusive = [...union].filter(
    (id) => docIdsPerCol.filter((col) => col.includes(id)).length === 1,
  );
  // exact: the sr-only summary also mentions the phrase "only here".
  const badges = await page.getByText("only here", { exact: true }).count();
  expect(badges).toBe(exclusive.length);
});

import { expect, test } from "@playwright/test";

/**
 * Document page (B3): metadata, highlighted body content and
 * lexical similar documents, reached by clicking a real result.
 */

test("result click opens the document with highlights and similars", async ({
  page,
}) => {
  await page.goto("/search?q=telescope");
  await page
    .getByRole("heading", { name: "Telescope Shaped Keyholes" })
    .getByRole("link")
    .click();
  await expect(page).toHaveURL(/\/documents\//);

  await expect(
    page.getByRole("heading", { name: "Telescope Shaped Keyholes", level: 1 }),
  ).toBeVisible();

  const metadata = page.getByLabel("Document metadata");
  await expect(metadata).toContainText("scifact://fixture-26");

  const content = page.getByLabel("Document content");
  await expect(content).toContainText("Victorian craftsmen made");
  await expect(content.getByText(/highlighted matches for telescop/)).toBeVisible();
  await expect(content.locator("mark").first()).toHaveText(/telescope/i);

  const similar = page.getByLabel("Similar documents");
  await expect(similar).toBeVisible();
  await expect(similar).toContainText(/lexical/i);
});

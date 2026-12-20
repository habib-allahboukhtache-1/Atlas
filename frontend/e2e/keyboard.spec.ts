import { expect, test } from "@playwright/test";

/**
 * Keyboard navigation (B4): j/k browse results, x toggles the
 * X-ray, Cmd/Ctrl+K opens the command palette, / focuses search.
 */

test("j/k move focus, x toggles X-ray, palette opens and closes", async ({
  page,
}) => {
  await page.goto("/search?q=telescope");
  await expect(
    page.getByRole("heading", { name: "Telescope Shaped Keyholes" }),
  ).toBeVisible();

  await page.evaluate(() => (document.activeElement as HTMLElement)?.blur());
  await page.keyboard.press("j");
  await expect(page.getByRole("link", { name: "Telescope Shaped Keyholes" })).toBeFocused();

  await page.keyboard.press("j");
  await expect(page.getByRole("link", { name: "Radio Telescope Array" })).toBeFocused();

  await page.keyboard.press("k");
  await expect(page.getByRole("link", { name: "Telescope Shaped Keyholes" })).toBeFocused();

  await page.keyboard.press("x");
  await expect(page.getByText("tf=2 df=5 weight=1")).toBeVisible();

  await page.keyboard.press("ControlOrMeta+k");
  await expect(
    page.getByRole("dialog", { name: "Command palette" }),
  ).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(
    page.getByRole("dialog", { name: "Command palette" }),
  ).toHaveCount(0);

  await page.keyboard.press("/");
  await expect(page.getByLabel("Search query")).toBeFocused();
});

test("typing in the search field is never hijacked", async ({ page }) => {
  await page.goto("/search?q=telescope");
  const input = page.getByLabel("Search query");
  await input.click();
  // j/k/x typed into the field must edit the text, not navigate.
  await input.pressSequentially("jxk");
  await expect(input).toHaveValue(/jxk$/);
});

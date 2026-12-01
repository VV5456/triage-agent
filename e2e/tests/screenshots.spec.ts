// README screenshots. Opt-in:  SCREENSHOTS=1 npx playwright test screenshots
import { expect, test } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const out = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "docs", "images");

test.skip(!process.env.SCREENSHOTS, "set SCREENSHOTS=1 to regenerate README images");
test.use({ viewport: { width: 1200, height: 900 }, colorScheme: "light" });

test("capture dashboard screenshots", async ({ page, request }) => {
  await request.post("http://127.0.0.1:9100/__reset");
  await page.goto("/");
  await page.getByLabel("Issue number").fill("101");
  await page.getByRole("button", { name: "Run triage" }).click();
  await expect(page.getByTestId("status")).toHaveText("Awaiting approval", { timeout: 60_000 });
  await page.screenshot({ path: path.join(out, "review.png"), fullPage: true });

  await page.getByRole("button", { name: /Approve & post/ }).click();
  await expect(page.getByTestId("status")).toHaveText("Posted");
  await page.screenshot({ path: path.join(out, "posted.png"), fullPage: true });

  await page.goto("/evals");
  await page.getByRole("row", { name: /fixture run/ }).click();
  await page.screenshot({ path: path.join(out, "evals.png"), fullPage: true });
});

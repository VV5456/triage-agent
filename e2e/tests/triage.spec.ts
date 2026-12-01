import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const FAKE = "http://127.0.0.1:9100";

interface Post {
  repo: string;
  kind: string;
  title?: string;
  body: string;
}

async function posts(request: APIRequestContext): Promise<Post[]> {
  return (await request.get(`${FAKE}/__posts`)).json();
}

async function startTriage(page: Page, issue: string) {
  await page.goto("/");
  await page.getByLabel("Issue number").fill(issue);
  await page.getByRole("button", { name: "Run triage" }).click();
  await expect(page).toHaveURL(/\/triages\/[a-f0-9]{24}$/);
}

test.beforeEach(async ({ request }) => {
  await request.post(`${FAKE}/__reset`);
});

test("triage → review → edit → approve posts once, to the sandbox only", async ({ page, request }) => {
  await startTriage(page, "101");

  // The agent runs, then pauses at the LangGraph interrupt for human approval.
  await expect(page.getByTestId("status")).toHaveText("Awaiting approval", { timeout: 60_000 });
  await expect(page.getByRole("link", { name: /model_validate rejects Optional/ })).toBeVisible();

  // Duplicate found through MCP search; the newer issue #150 is never offered (leakage guard).
  const dupes = page.getByTestId("duplicate");
  await expect(dupes).toHaveCount(1);
  await expect(dupes.first()).toContainText("#42");
  await expect(page.getByText("#150")).toHaveCount(0);

  // Labels are limited to the repo's real labels (the fake LLM also suggested "made-up-label").
  await expect(page.locator(".chip", { hasText: "bug V2" })).toBeVisible();
  await expect(page.locator(".chip", { hasText: "made-up-label" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "pydantic/main.py" })).toBeVisible();

  // Nothing has been posted before approval.
  expect(await posts(request)).toEqual([]);

  // Edit the draft: drop a label, rewrite the reply, approve.
  await page.getByRole("button", { name: "remove topic-validation" }).click();
  await page.getByLabel("Reply").fill("Thanks! This is a duplicate of #42 — closing in favour of it.");
  await page.getByRole("button", { name: /Approve & post to VV5456\/triage-sandbox/ }).click();

  await expect(page.getByTestId("status")).toHaveText("Posted");
  await expect(page.getByText(/Posted to VV5456\/triage-sandbox/)).toBeVisible();

  const sent = await posts(request);
  expect(sent).toHaveLength(1);
  expect(sent[0].repo).toBe("VV5456/triage-sandbox");
  expect(sent[0].kind).toBe("issue"); // upstream issue -> mirrored as a sandbox issue
  expect(sent[0].title).toBe("Triage: pydantic/pydantic issue 101");
  expect(sent[0].body).not.toContain("github.com/pydantic"); // no backlink notifications upstream
  expect(sent[0].body).toContain("closing in favour of it");
  expect(sent[0].body).toContain("bug V2");
  expect(sent[0].body).not.toContain("topic-validation");

  // The trace shows the whole graph path, ending in post + save.
  const steps = page.locator(".trace tbody tr td:first-child");
  await expect(steps).toHaveText(["fetch_issue", "plan_search", "search", "analyze", "review", "post", "save"]);

  // The run is listed on the home page with its final status.
  await page.getByRole("link", { name: "← All triages" }).click();
  await expect(page.getByRole("row", { name: /pydantic\/pydantic#101/ }).first()).toContainText("Posted");
});

test("reject saves the decision and posts nothing", async ({ page, request }) => {
  await startTriage(page, "101");
  await expect(page.getByTestId("status")).toHaveText("Awaiting approval", { timeout: 60_000 });
  await page.getByRole("button", { name: "Reject" }).click();
  await expect(page.getByTestId("status")).toHaveText("Rejected");
  await expect(page.getByText("Nothing was posted")).toBeVisible();
  expect(await posts(request)).toEqual([]);
});

test("the agent searches again when the first round finds nothing", async ({ page }) => {
  await startTriage(page, "102");
  await expect(page.getByTestId("status")).toHaveText("Awaiting approval", { timeout: 60_000 });
  await expect(page.getByTestId("duplicate").first()).toContainText("#42");
  const steps = page.locator(".trace tbody tr td:first-child");
  await expect(steps).toHaveText(["fetch_issue", "plan_search", "search", "analyze", "search", "analyze"]);
});

test("a missing issue fails cleanly", async ({ page, request }) => {
  await startTriage(page, "99999");
  await expect(page.getByTestId("status")).toHaveText("Failed", { timeout: 60_000 });
  await expect(page.getByText(/Not found/)).toBeVisible();
  expect(await posts(request)).toEqual([]);
});

test("evals page shows runs and per-issue results", async ({ page }) => {
  await page.goto("/evals");
  const row = page.getByRole("row", { name: /fixture run/ });
  await expect(row).toContainText("graph");
  await expect(row).toContainText("50%");
  await row.click();
  await expect(page.getByRole("row", { name: "#14211 #13519" })).toBeVisible();
  await expect(page.getByRole("row", { name: /#14328 #14066 #14066/ })).toHaveClass(/hit/);
});

test("health bar shows MongoDB, agent and sandbox repo", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByLabel("service status")).toContainText("posts to VV5456/triage-sandbox");
  await expect(page.locator(".dot.ok")).toHaveCount(2);
});

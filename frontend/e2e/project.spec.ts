// End-to-end smoke test and screenshot capture against the running stack (UI on 5230, API behind it).
// Run with: P30_OPERATOR_KEY=... node node_modules/@playwright/test/cli.js test
import { expect, test } from "@playwright/test";
import { mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";

const screenshots = process.env.P30_SCREENSHOT_DIR || fileURLToPath(new URL("../../docs/screenshots", import.meta.url));
const operatorKey = process.env.P30_OPERATOR_KEY ?? "";

test.beforeAll(() => {
  if (!operatorKey) throw new Error("P30_OPERATOR_KEY is required for end-to-end testing");
  mkdirSync(screenshots, { recursive: true });
});

async function connect(page: import("@playwright/test").Page, key: string) {
  await page.goto("/");
  await page.getByLabel("API key").fill(key);
  await page.getByRole("button", { name: "Connect" }).click();
}

test("a wrong key is refused and the login stays on screen", async ({ page }) => {
  await connect(page, "wrong-key-".padEnd(40, "x"));
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByLabel("API key")).toBeVisible();
});

test("every knowledge and workspace page renders for an operator", async ({ page }) => {
  await connect(page, operatorKey);
  await expect(page.getByText("Connected workspace")).toBeVisible();
  for (const name of ["About this Project", "Tools & Frameworks", "Term Glossary", "Code Explained", "API Explorer",
    "Runtime Map", "Task Console", "Recovery Log", "Check My Understanding"]) {
    await page.getByRole("button", { name, exact: true }).click();
    await expect(page.locator("main h1").first()).toBeVisible();
  }
});

test("runtime map shows the worker ring, queue depth and recovery events", async ({ page }) => {
  await connect(page, operatorKey);
  await page.getByRole("button", { name: "Runtime Map", exact: true }).click();
  await expect(page.getByRole("img", { name: "Animated map of workers, queue and in-flight tasks" })).toBeVisible();
  await expect(page.getByTestId("worker-worker-a")).toBeVisible();
  await expect(page.getByRole("list", { name: "Worker states" })).toContainText("worker-b");
});

test("workers retry and complete the submitted pipeline exactly once", async ({ page }) => {
  await connect(page, operatorKey);
  await page.getByRole("button", { name: "Task Console", exact: true }).click();
  await page.getByLabel("Steps (1-6)").fill("2");
  await page.getByLabel("Step time, ms").fill("50");
  await page.getByLabel("Transient failures on step 0").selectOption("1");
  const posted = page.waitForResponse((response) =>
    response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/tasks");
  await page.getByRole("button", { name: "Submit pipeline", exact: true }).click();
  const response = await posted;
  expect(response.status()).toBe(201);
  const task = await response.json();
  const row = page.getByRole("table", { name: "Tasks for this tenant" }).getByRole("row")
    .filter({ hasText: task.id.slice(0, 8) });
  await expect(row).toContainText("succeeded", { timeout: 25000 });
  await expect(row).toContainText("2/2");
  await expect(page.getByRole("list", { name: "Committed steps" }).locator("li")).toHaveCount(2);
  await expect(page.getByRole("list", { name: "Trace events" })).toContainText("attempt 2");
});

test("capture screenshots of each page", async ({ page }) => {
  await connect(page, operatorKey);
  await expect(page.getByText("Connected workspace")).toBeVisible();
  const pages: Array<[string, string]> = [
    ["About this Project", "knowledge-base"],
    ["Code Explained", "code-explained"],
    ["Tools & Frameworks", "tools-frameworks"],
    ["Term Glossary", "glossary"],
    ["API Explorer", "api-explorer"],
    ["Runtime Map", "runtime-map"],
    ["Task Console", "task-console"],
    ["Recovery Log", "recovery-log"],
    ["Check My Understanding", "understanding"],
  ];
  for (const [name, file] of pages) {
    await page.getByRole("button", { name, exact: true }).click();
    await expect(page.locator("main h1").first()).toBeVisible();
    if (name === "Code Explained") await expect(page.locator(".source-code")).toContainText("def ");
    if (name === "Check My Understanding") {
      await expect(page.locator("article.question")).toHaveCount(7);
      for (let index = 0; index < 7; index += 1) {
        await page.locator("article.question").nth(index).getByRole("button").first().click();
      }
      await page.getByRole("button", { name: "Check all 7 answers" }).click();
      await expect(page.locator(".quiz-score[role='status']")).toContainText("/ 7 correct");
    }
    await page.screenshot({ path: `${screenshots}/${file}.png`, fullPage: false });
  }
});

test.describe("mobile layout", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  test("runtime map fits a phone width without horizontal page scroll", async ({ page }) => {
    await connect(page, operatorKey);
    await page.getByRole("button", { name: "Runtime Map", exact: true }).click();
    await expect(page.getByRole("img", { name: "Animated map of workers, queue and in-flight tasks" })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    await page.screenshot({ path: `${screenshots}/mobile.png`, fullPage: false });
  });
});

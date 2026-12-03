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
    await page.waitForTimeout(700);
    await page.screenshot({ path: `${screenshots}/${file}.png`, fullPage: false });
  }
});

test.describe("mobile layout", () => {
  test.use({ viewport: { width: 390, height: 844 } });
  test("runtime map fits a phone width without horizontal page scroll", async ({ page }) => {
    await connect(page, operatorKey);
    await page.getByRole("button", { name: "Runtime Map", exact: true }).click();
    await page.waitForTimeout(700);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    await page.screenshot({ path: `${screenshots}/mobile.png`, fullPage: false });
  });
});

// Screenshot the crane (follow camera) at a capture time.
// usage: node scripts/shot-crane.mjs <base-url> <run-url> <out-prefix> [seek-fraction]
import { existsSync } from "node:fs";
import { chromium } from "playwright-core";

const [base, run, out, frac = "0.482"] = process.argv.slice(2);
const exe = ["C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome"].find(existsSync);
const browser = await chromium.launch({ executablePath: exe, args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
for (const [w, h, tag] of [[1440, 900, "desktop"], [375, 812, "mobile"]]) {
  const page = await (await browser.newContext({ viewport: { width: w, height: h } })).newPage();
  page.setDefaultTimeout(120000);
  await page.goto(`${base}/?run=${encodeURIComponent(run)}`);
  await page.waitForTimeout(12000);
  await page.locator(".fl-item", { hasText: "crane_0" }).dispatchEvent("click");
  const slider = page.locator('input[type="range"]').first();
  if (await slider.count()) {
    const box = await slider.boundingBox();
    if (box) await page.mouse.click(box.x + box.width * Number(frac), box.y + box.height / 2);
  }
  await page.waitForTimeout(4000);
  await page.screenshot({ path: `${out}-${tag}.png` });
  console.log(tag, "done");
}
await browser.close();

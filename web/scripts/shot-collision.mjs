// Screenshot a collision-demo run in the viewer just after chosen mission times.
// usage: node scripts/shot-collision.mjs <base-url> <run-url-with-trailing-slash> <out-prefix> [t1,t2,...]
// Writes <out-prefix>-desktop-<t>.png (1440x900) and <out-prefix>-mobile-<t>.png (375x812),
// Set NO_SHEET=1 to keep the mobile details sheet closed (shows the 3D marker instead of the list).
// and prints the number of collision entries listed in the panel.
import { existsSync } from "node:fs";
import { chromium } from "playwright-core";

const [base, run, out, times = "35"] = process.argv.slice(2);
const exe = ["C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe", "/usr/bin/google-chrome"].find(existsSync);
const browser = await chromium.launch({ executablePath: exe, args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
for (const [w, h, tag] of [[1440, 900, "desktop"], [375, 812, "mobile"]]) {
  const page = await (await browser.newContext({ viewport: { width: w, height: h } })).newPage();
  const errors = [];
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));
  await page.goto(`${base}/?run=${encodeURIComponent(run)}`);
  await page.waitForFunction(() => window.__viewer?.ready(), null, { timeout: 60000 }).catch(() => {});
  await page.waitForTimeout(3000);
  for (const tk of times.split(",")) {
    await page.evaluate((v) => window.__viewer.seek(v === "end" ? window.__viewer.duration() : Number(v)), tk);
    await page.waitForTimeout(1800);
    if (tag === "mobile" && !process.env.NO_SHEET) {
      const sheet = page.getByText("Run details", { exact: false }).first();
      if (await sheet.count()) await sheet.click().catch(() => {});
      await page.waitForTimeout(800);
    }
    const first = page.locator("button.item.coll").first();
    if (await first.count()) await first.scrollIntoViewIfNeeded().catch(() => {});
    await page.waitForTimeout(500);
    await page.screenshot({ path: `${out}-${tag}-${tk}.png`, timeout: 180000 });
  }
  const texts = await page.locator("button.item.coll").allInnerTexts();
  console.log(tag, "entries:", JSON.stringify(texts));
  const listed = await page.locator("button.item.coll").count();
  console.log(tag, "collision entries in panel:", listed, "console errors:", errors.length, errors.slice(0, 3));
}
await browser.close();

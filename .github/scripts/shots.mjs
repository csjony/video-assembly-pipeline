// Opens the demo page in a real browser: the film must load, a click on the storyboard must
// jump both cuts, and the page must pass axe on a desktop and a phone. Saves screenshots.
//   node shots.mjs <site url> <out dir>
import AxeBuilder from "@axe-core/playwright";
import { chromium } from "playwright";

const [base, out] = process.argv.slice(2);
const browser = await chromium.launch({ channel: "chrome" }); // Chrome plays H.264
const errors = [];
for (const [name, viewport] of [["desktop", { width: 1440, height: 900 }], ["phone", { width: 390, height: 844 }]]) {
  const context = await browser.newContext({ viewport });
  const page = await context.newPage();
  page.on("pageerror", (e) => errors.push(`${name}: ${e.message}`));
  await page.goto(base);
  await page.locator("body[data-ready]").waitFor();
  await page.waitForFunction(() => document.getElementById("main").readyState >= 1);
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${out}/${name}.png` });
  for (const [i, shot] of [[2, "lens"], [3, "rhythm"]]) {
    await page.locator(".scene").nth(i).click();
    await page.waitForTimeout(1200);
    const [a, b] = await page.evaluate(() => [document.getElementById("main").currentTime, document.getElementById("vertical").currentTime]);
    if (a < 5 || Math.abs(a - b) > 0.3) errors.push(`${name}: the cuts are at ${a} s and ${b} s`);
    if (name === "desktop") await page.screenshot({ path: `${out}/${shot}.png` });
  }
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  if (wide) errors.push(`${name}: the page scrolls sideways`);
  const { violations } = await new AxeBuilder({ page }).analyze();
  errors.push(...violations.map((v) => `${name}: ${v.id} on ${v.nodes[0].target}`));
}
await browser.close();
if (errors.length) throw new Error(errors.join("\n"));
console.log("the film loads, both cuts jump together, no accessibility problems");

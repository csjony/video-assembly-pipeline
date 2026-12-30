// Opens the demo page in a real browser: the film must load, a click on the storyboard must
// jump both cuts, and the page must pass axe on a desktop and a phone. Saves screenshots.
//   node shots.mjs <site dir> <out dir>
import AxeBuilder from "@axe-core/playwright";
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join } from "node:path";
import { chromium } from "playwright";

const [site, out] = process.argv.slice(2);
// A small file server that answers range requests, as GitHub Pages does; without them a
// browser can't jump inside a video.
const TYPES = { ".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".json": "application/json", ".mp4": "video/mp4", ".jpg": "image/jpeg", ".woff2": "font/woff2" };
const server = createServer((req, res) => {
  const path = join(site, new URL(req.url, "http://x").pathname.replace(/\/$/, "/index.html"));
  if (!existsSync(path)) return res.writeHead(404).end();
  const { size } = statSync(path);
  const range = /bytes=(\d+)-(\d*)/.exec(req.headers.range ?? "");
  const [start, end] = range ? [Number(range[1]), range[2] ? Number(range[2]) : size - 1] : [0, size - 1];
  const headers = { "content-type": TYPES[extname(path)] ?? "text/plain", "accept-ranges": "bytes", "content-length": end - start + 1 };
  if (range) headers["content-range"] = `bytes ${start}-${end}/${size}`;
  res.writeHead(range ? 206 : 200, headers);
  createReadStream(path, { start, end }).pipe(res);
}).listen(0);
const base = `http://localhost:${server.address().port}/`;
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
server.close();
server.closeAllConnections();
if (errors.length) throw new Error(errors.join("\n"));
console.log("the film loads, both cuts jump together, no accessibility problems");

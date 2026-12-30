// Renders the demo film's pictures from scenes.html into ../media, frame by frame.
//   npm i playwright && node demo/draw/draw.mjs      (needs FFmpeg)
import { spawn } from "node:child_process";
import { once } from "node:events";
import { chromium } from "playwright";

const here = new URL(".", import.meta.url);
const media = new URL("../media/", here).pathname;
const FPS = 30;
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
await page.goto(new URL("scenes.html", here).href);
await page.evaluate(() => window.ready);
const frame = (name, t, type) =>
  page.evaluate(([n, t, type]) => (window.draw(n, t), document.getElementById("c").toDataURL(type, 0.95)), [name, t, type]).then((u) => Buffer.from(u.split(",")[1], "base64"));

for (const [name, seconds] of [["beam", 14], ["rhythm", 16]]) {
  const ff = spawn("ffmpeg", ["-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-c:v", "mjpeg", "-r", String(FPS), "-i", "-",
    "-c:v", "libx264", "-preset", "slow", "-crf", "21", "-pix_fmt", "yuv420p", `${media}${name}.mp4`], { stdio: ["pipe", "inherit", "inherit"] });
  for (let i = 0; i < seconds * FPS; i++) if (!ff.stdin.write(await frame(name, i / FPS, "image/jpeg"))) await once(ff.stdin, "drain");
  ff.stdin.end();
  await once(ff, "close");
}
(await import("node:fs")).writeFileSync(`${media}lens.png`, await frame("lens", 0, "image/png"));
await browser.close();

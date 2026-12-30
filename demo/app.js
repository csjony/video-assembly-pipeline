// The demo page: the storyboard, both cuts of the film and a timeline, all from the files the
// tool wrote (report.json, command.txt, chapters.txt) and kept in step with the video.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const get = (f, kind = "json") => fetch(f).then((r) => (r.ok ? r[kind]() : Promise.reject(new Error(f))));
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

const [report, storyboard, command, chapters] = await Promise.all([
  get("report.json"), get("storyboard.json", "text"), get("command.txt", "text"), get("chapters.txt", "text"),
]);
const board = JSON.parse(storyboard);
const video = $("main"), vertical = $("vertical");
const T = report.total, pc = (t) => `${(100 * t) / T}%`;
const KIND = { title: "Title card", clip: "Clip", image: "Still picture" };
const NAMES = { fade: "fades in", circleopen: "opens as a circle", slideup: "slides up", fadeblack: "fades from black", wipeleft: "wipes in", dissolve: "dissolves in" };

// ---- The storyboard: what was written for each scene ----
const colour = (json) => esc(json).replace(/&quot;([\w]+)&quot;:/g, '<span class="k">$1</span>:').replace(/&quot;(.*?)&quot;/g, '<span class="s">$1</span>');
const written = (s) => Object.entries(s).filter(([k]) => k !== "type").map(([k, v]) => `"${k}": ${typeof v === "object" ? Object.values(v).join(", ") : JSON.stringify(v)}`).join("\n");
$("scenes").innerHTML = report.scenes.map((s, i) => `<li><button type="button" class="scene" data-i="${i}" aria-expanded="false" aria-controls="w${i}"><time>${clock(s.start)}</time>
  <span><b>${esc(s.type === "title" ? s.label : s.lower_third || (s.type === "clip" ? "The turning beam" : s.label))}</b><span>${KIND[s.type]}, ${s.duration.toFixed(0)} s${s.transition ? `, ${NAMES[s.transition.type] ?? s.transition.type}` : ""}</span></span></button><pre id="w${i}" hidden>${colour(written(board.scenes[i]))}</pre></li>`).join("");

// ---- The timeline ----
const box = (cls, a, b, text = "", style = "") => `<i class="${cls}" style="left:${pc(a)};width:${pc(b - a)};${style}">${esc(text)}</i>`;
const film = report.scenes.map((s, i) => {
  const next = report.scenes[i + 1]?.start ?? T;
  return `<i data-i="${i}" style="left:${pc(s.start)};width:${pc(next - s.start)};background-image:url(frames/${i}.jpg)"></i>` + (s.transition ? box("cut", s.start, s.start + s.transition.duration) : "");
}).join("");
const voice = report.scenes.filter((s) => s.voiceover).map((s) => box("", s.start, s.start + s.voiceover, "Voice")).join("");
const subs = report.cues.map(([a, b, text]) => box("", a, b - 0.05, text)).join("");
// Loudness every tenth of a second, from -42 to -8 LUFS, drawn up and down from the middle.
const lo = -42, hi = -8, high = (v) => Math.max(0.02, (Math.min(hi, Math.max(lo, v)) - lo) / (hi - lo)) * 28;
const pts = report.loudness.momentary.filter(([t]) => t <= T);
const speaking = (t) => report.scenes.some((s) => s.voiceover && t >= s.start && t <= s.start + s.voiceover);
const wave = pts.filter((_, i) => i % 2 === 0).map(([t, v]) => `<rect x="${((1000 * t) / T).toFixed(1)}" y="${(29 - high(v)).toFixed(1)}" width="3.6" height="${(2 * high(v)).toFixed(1)}" rx="1.5" fill="${speaking(t) ? "#7fa8ff" : "#5b6072"}"/>`).join("");
const ticks = Array.from({ length: Math.floor(T / 5) + 1 }, (_, i) => `<span style="left:${pc(i * 5)}">${clock(i * 5)}</span>`).join("");
$("line").innerHTML = `<div class="ticks">${ticks}</div><div class="track film"><span>Picture</span>${film}</div><div class="track voice"><span>Voice</span>${voice}</div>
  <div class="track subs"><span>Subtitles</span>${subs}</div><div class="track sound"><span>Sound level</span><svg viewBox="0 0 1000 58" preserveAspectRatio="none" aria-hidden="true">${wave}</svg></div><div class="head" id="head"></div>`;

const seek = (t) => { video.currentTime = t; vertical.currentTime = t; };
$("line").addEventListener("click", (e) => {
  const r = $("line").querySelector(".film").getBoundingClientRect();
  const t = ((e.clientX - r.left) / r.width) * T;
  if (t >= 0 && t <= T) seek(t);
});
const buttons = [...document.querySelectorAll(".scene")], frames = [...document.querySelectorAll(".film i[data-i]")];
let current = -1;
function show(i, scroll = true) {
  if (i === current) return;
  current = i;
  buttons.forEach((b, n) => { b.setAttribute("aria-expanded", String(n === i)); $(`w${n}`).hidden = n !== i; });
  frames.forEach((f, n) => f.classList.toggle("on", n === i));
  const list = $("scenes");
  if (scroll && list.scrollHeight > list.clientHeight) list.scrollTo({ top: buttons[i].offsetTop - list.offsetTop, behavior: "smooth" });
}
$("scenes").addEventListener("click", (e) => { const b = e.target.closest(".scene"); if (!b) return; const s = report.scenes[b.dataset.i]; seek(s.start + (s.transition?.duration ?? 0) + 0.05); });

function tick() {
  const t = video.currentTime;
  $("head").style.left = `calc(104px + (100% - 120px) * ${t / T})`;
  show(Math.max(0, report.scenes.findLastIndex((s) => t >= s.start)));
  requestAnimationFrame(tick);
}
requestAnimationFrame(tick);
video.addEventListener("play", () => { vertical.currentTime = video.currentTime; vertical.play().catch(() => {}); });
video.addEventListener("pause", () => vertical.pause());
video.addEventListener("seeked", () => { if (Math.abs(vertical.currentTime - video.currentTime) > 0.3) vertical.currentTime = video.currentTime; });

// ---- What came out ----
const L = report.loudness;
$("facts").innerHTML = [
  ["2 cuts", "Wide for the web and vertical for phones, from the same storyboard."],
  [`${Math.round(T)} seconds`, `${report.scenes.length} scenes with ${report.scenes.filter((s) => s.transition).length} transitions, joined in one render.`],
  [`${L.integrated} LUFS`, `Measured loudness. The storyboard asked for ${report.target_loudness}.`],
  [`${L.true_peak} dB`, "Loudest peak, below the -1 dB that video sites ask for."],
].map(([a, b]) => `<div><dt>${esc(a)}</dt><dd>${esc(b)}</dd></div>`).join("");
$("json").textContent = storyboard.trim();
$("command").textContent = command.trim().replace(/-filter_complex '([^']*)'/, (_, g) => `-filter_complex '\n  ${g.split(";").join(";\n  ")}\n'`);
$("chapters").textContent = chapters.trim();
document.body.dataset.ready = "1";

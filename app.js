// The demo page: a timeline drawn from the tool's JSON report, synced to the video.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const get = (f, kind = "json") => fetch(f).then((r) => (r.ok ? r[kind]() : Promise.reject(new Error(f))));
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const COLORS = { title: "#8b7cf6", clip: "#4c9be8", image: "#e8b04a" };

const [report, storyboard, command, chapters] = await Promise.all([
  get("report.json"), get("storyboard.json", "text"), get("command.txt", "text"), get("chapters.txt", "text"),
]);
const video = $("main");
const vertical = $("vertical");
const T = report.total;

// ---- Timeline ----
const W = 1000, left = 92, right = 10, plot = W - left - right;
const x = (t) => left + (t / T) * plot;
const rows = [
  { key: "scenes", label: "Scenes", y: 6, h: 34 },
  { key: "voice", label: "Voice-over", y: 48, h: 18 },
  { key: "subs", label: "Subtitles", y: 72, h: 18 },
  { key: "loud", label: "Loudness", y: 98, h: 70 },
];
const H = 196;
let svg = "";
for (const r of rows) svg += `<text x="0" y="${r.y + r.h / 2 + 4}">${r.label}</text>`;
for (const s of report.scenes) {
  const x0 = x(s.start), x1 = x(s.start + s.duration);
  svg += `<rect x="${x0}" y="6" width="${x1 - x0}" height="34" rx="4" fill="${COLORS[s.type]}" fill-opacity="0.85"/>`;
  if (s.transition) {
    const t1 = x(s.start + s.transition.duration);
    svg += `<rect x="${x0}" y="6" width="${t1 - x0}" height="34" fill="url(#hatch)"/>`;
  }
  svg += `<text class="lbl" x="${x0 + 6}" y="21" style="fill:#fff">${esc(s.type)}</text>`;
  svg += `<text x="${x0 + 6}" y="34" style="fill:#fff;opacity:.85">${esc(s.transition ? s.transition.type : s.index ? "cut" : "")}</text>`;
  if (s.voiceover) svg += `<rect x="${x0}" y="48" width="${x(s.start + s.voiceover) - x0}" height="18" rx="3" fill="#4fd18b" fill-opacity="0.8"/>`;
  if (s.subtitle) svg += `<rect x="${x0 + 1}" y="72" width="${x1 - x0 - 2}" height="18" rx="3" fill="#9aa6c4" fill-opacity="0.45"><title>${esc(s.subtitle)}</title></rect>`;
}
// Loudness: momentary LUFS from -40 to -6, with the target.
const lo = -40, hi = -6, ly = (v) => 98 + 70 - ((Math.max(lo, Math.min(hi, v)) - lo) / (hi - lo)) * 70;
const pts = report.loudness.momentary.filter(([t]) => t <= T).map(([t, m]) => `${x(t).toFixed(1)},${ly(m).toFixed(1)}`).join(" ");
svg += `<line x1="${left}" x2="${W - right}" y1="${ly(report.target_loudness)}" y2="${ly(report.target_loudness)}" stroke="#ff6b7a" stroke-dasharray="4 4"/>`;
svg += `<text x="${W - right - 4}" y="${ly(report.target_loudness) - 4}" text-anchor="end">target ${report.target_loudness} LUFS</text>`;
svg += `<polyline points="${pts}" fill="none" stroke="#6ea8ff" stroke-width="1.6"/>`;
for (let t = 0; t <= T; t += 2) svg += `<text x="${x(t)}" y="186" text-anchor="middle">${clock(t)}</text>`;
svg += `<line id="playhead" x1="${left}" x2="${left}" y1="2" y2="172" stroke="var(--text)" stroke-width="2"/>`;
const el = $("timeline");
el.setAttribute("viewBox", `0 0 ${W} ${H}`);
el.innerHTML = `<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="3" height="6" fill="#fff" fill-opacity="0.35"/></pattern></defs>${svg}`;
$("legend").innerHTML = [["#8b7cf6", "title card"], ["#4c9be8", "clip"], ["#e8b04a", "still image"], ["#4fd18b", "voice-over"], ["#6ea8ff", "loudness, momentary"]]
  .map(([c, l]) => `<span><i style="background:${c}"></i>${l}</span>`).join("") + "<span>Hatched: the transition into a scene, overlapping the one before</span>";

function seek(t) {
  video.currentTime = t;
  vertical.currentTime = t;
}
el.addEventListener("click", (e) => {
  const box = el.getBoundingClientRect();
  const t = (((e.clientX - box.left) / box.width) * W - left) / plot * T;
  if (t >= 0 && t <= T) seek(t);
});

// ---- Chapters ----
$("chapters").innerHTML = report.chapters.map(([t, title]) => `<button data-t="${t}"><span>${clock(t)}</span>${esc(title)}</button>`).join("");
$("chapters").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { seek(Number(b.dataset.t)); video.play(); } });

function tick() {
  const t = video.currentTime;
  $("playhead").setAttribute("x1", x(t)); $("playhead").setAttribute("x2", x(t));
  let current = -1;
  report.chapters.forEach(([s], i) => { if (t >= s) current = i; });
  [...$("chapters").children].forEach((b, i) => b.classList.toggle("on", i === current));
  requestAnimationFrame(tick);
}
requestAnimationFrame(tick);
video.addEventListener("play", () => { vertical.currentTime = video.currentTime; vertical.play().catch(() => {}); });
video.addEventListener("pause", () => vertical.pause());
video.addEventListener("seeked", () => { if (Math.abs(vertical.currentTime - video.currentTime) > 0.3) vertical.currentTime = video.currentTime; });

// ---- Stats and code ----
const L = report.loudness;
const onTarget = Math.abs(L.integrated - report.target_loudness) <= 1;
$("stats").innerHTML = [
  [`${T.toFixed(1)} s`, `${report.scenes.length} scenes, ${report.width}×${report.height}`],
  [`${L.integrated} LUFS`, `loudness, target ${report.target_loudness}`, onTarget ? "ok" : ""],
  [`${L.true_peak} dBFS`, "true peak"],
  [`${L.range} LU`, "loudness range"],
].map(([b, s, c]) => `<div class="stat ${c || ""}"><b>${esc(b)}</b><span>${esc(s)}</span></div>`).join("");
$("yt").textContent = chapters.trim();

const graphLines = (cmd) => cmd.replace(/-filter_complex '([^']*)'/, (_, g) => `-filter_complex '\n  ${g.split(";").join(";\n  ")}\n'`);
const CODE = {
  storyboard: [storyboard, "Every field is checked with pydantic before anything runs: types, ranges, even sizes for H.264."],
  command: [graphLines(command), `One FFmpeg run, no intermediate files: ${command.match(/-filter_complex/g)?.length ? command.split("-filter_complex")[1].split(";").length : 0} filter statements, here split one per line.`],
};
function show(tab) {
  [...$("tabs").children].forEach((b) => b.classList.toggle("on", b.dataset.t === tab));
  $("code").textContent = CODE[tab][0];
  $("code-note").textContent = CODE[tab][1];
}
$("tabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) show(b.dataset.t); });
show("storyboard");
document.body.dataset.ready = "1";

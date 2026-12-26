// Before the web client's item preview starts: a clock that only itempreview.js moves, and the page it expects.
let now = 1000;
export const frames = [];
export const clock = { get now() { return now; }, set now(value) { now = value; } };
performance.now = () => now;
window.requestAnimationFrame = frame => { frames.push(frame); return frames.length; };
document.body.innerHTML = '<canvas id="view" width="1600" height="900"></canvas><div id="controls"></div><span id="status"></span>';

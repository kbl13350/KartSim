// Slice between bounded section solvers. Wall-clock latency (including browser
// rendering and time spent suspended in a background tab) is not a geometry
// budget: it must never turn all later sections into cached fallback surfaces.
// Solvers retain their own deterministic contact/fragment/vertex limits.
export async function processSections(sections, visit, {
  assertActive = () => {}, onProgress = () => {}, maxBatch = 4, sliceMs = 12,
  now = () => performance.now(),
  yieldControl = () => new Promise(resolve => setTimeout(resolve, 0)),
} = {}) {
  let started = now(), batch = 0;
  for (let index = 0; index < sections.length; index++) {
    assertActive();
    visit(sections[index], index);
    assertActive();
    if (++batch >= maxBatch || now() - started >= sliceMs) {
      onProgress(index + 1, sections.length);
      await yieldControl();
      assertActive();
      started = now(); batch = 0;
    }
  }
}

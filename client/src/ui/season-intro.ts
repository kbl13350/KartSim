import { WebGLRenderer, type Mesh } from "three";
import { ActionSceneView, loadActionScene, type ActionSceneClip } from "../story/mission-result-action";
import type { BmlLibrary } from "./bml-kit";
import { popupLayer, trapPopupKeys, type PopupLayer } from "./game-popups";
import { lobbyAnnouncement } from "./season-art";

const intro = "zeta_/cn/logo/intro/bgIntro.1s";

/** The logo stage is a camera animation in the client archive, with no
 * layout controls. Never hold up sign-in on a missing scene or a lost context. */
export async function playSeasonIntro(library: BmlLibrary, root: HTMLElement, replay = false) {
  const announcement = lobbyAnnouncement(Date.now());
  if (!announcement || !library.canonicalCandidates(intro).length || !root.isConnected) return;
  const key = `kartsim.intro.${announcement.from}`;
  if (!replay && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
  try {
    if (!replay && localStorage.getItem(key)) return;
  } catch {
    /* Storage can be disabled. */
  }

  const textures = new Map<string, { dispose(): void }>();
  let layer: PopupLayer | undefined;
  let clip: ActionSceneClip | undefined;
  let renderer: WebGLRenderer | undefined;
  let release: (() => void) | undefined;
  let frame = 0;
  let stopped = false;
  let resolve!: () => void;
  const done = new Promise<void>((end) => {
    resolve = end;
  });
  const stop = () => {
    if (stopped) return;
    stopped = true;
    resolve();
  };
  const skip = (e: Event) => {
    e.preventDefault();
    stop();
  };
  const timeout = window.setTimeout(stop, 8500);
  const loading = loadActionScene(library, intro, textures, { orthographic: true });
  const clearTextures = () => {
    for (const texture of textures.values()) texture.dispose();
    textures.clear();
  };
  try {
    const loaded = await Promise.race([loading, done]);
    if (!loaded) {
      // A late completion must never attach itself over the next window.
      void loading
        .then(
          (scene) => scene.model.scene.dispose(),
          () => {},
        )
        .finally(clearTextures);
      return;
    }
    window.clearTimeout(timeout);
    clip = loaded;
    if (!root.isConnected || root.ownerDocument.hidden) return;
    const view = new ActionSceneView();
    renderer = new WebGLRenderer({ antialias: true });
    const gl = renderer,
      canvas = gl.domElement;
    canvas.setAttribute("aria-label", "熊猫主题片头，点击或按 Esc 跳过");
    canvas.tabIndex = 0;
    Object.assign(canvas.style, { width: "100%", height: "100%", display: "block" });
    canvas.addEventListener("webglcontextlost", stop);
    canvas.addEventListener("click", skip);
    // The logo planes are painted in authored hierarchy order. Transparent
    // texels from an earlier plane must not occlude the following layers.
    let order = 0;
    clip.model.scene.object.traverse((obj) => {
      const mesh = obj as Mesh;
      if (!mesh.isMesh) return;
      mesh.renderOrder = order++;
      for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) {
        if (material.transparent) material.depthWrite = false;
      }
    });
    gl.setSize(1600, 900, false);
    clip.model.scene.reset(0);
    const draw = (ms: number) => {
      gl.clear();
      view.draw(gl, loaded, ms, { scale: 4 / 3 });
    };
    draw(0);
    layer = popupLayer(root);
    layer.element.append(canvas);
    release = trapPopupKeys(canvas, {
      cancel: stop,
      confirm: stop,
      key: (e) => {
        if (e.code === "Space") skip(e);
      },
    });
    canvas.focus({ preventScroll: true });
    try {
      localStorage.setItem(key, "1");
    } catch {
      /* Optional preference. */
    }
    window.addEventListener("pagehide", stop);
    document.addEventListener("visibilitychange", stop);
    const start = performance.now();
    const tick = (now: number) => {
      if (stopped || !root.isConnected || now - start >= loaded.durationMs) {
        stop();
        return;
      }
      try {
        draw(Math.max(0, Math.trunc(now - start)));
        frame = requestAnimationFrame(tick);
      } catch (error) {
        console.warn("片头播放中断", error);
        stop();
      }
    };
    frame = requestAnimationFrame(tick);
    await done;
  } catch (error) {
    console.warn("片头载入失败", error);
  } finally {
    window.clearTimeout(timeout);
    cancelAnimationFrame(frame);
    window.removeEventListener("pagehide", stop);
    document.removeEventListener("visibilitychange", stop);
    release?.();
    layer?.dispose();
    clip?.model.scene.dispose();
    clearTextures();
    renderer?.dispose();
    renderer?.forceContextLoss();
  }
}

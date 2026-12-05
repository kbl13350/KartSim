// In-page editor for training-only collision walls.  Geometry comes from the
// shared bench module, so what the editor draws is what the headless harness
// appends to its collision surface.
import {
  BufferGeometry, DoubleSide, Float32BufferAttribute, Group, Line, LineBasicMaterial,
  LineSegments, Mesh, MeshBasicMaterial, Plane, Raycaster, Vector2, Vector3,
} from "three";
import { TransformControls } from "three/addons/controls/TransformControls.js";
import {
  normalizeWallDocument, virtualMapId, wallFromPoints, wallLength,
  wallLineSegments, wallMeshTriangles,
} from "../bench/virtual-walls.mjs";

const DRAFT_PREFIX = "kart-virtual-walls:draft:";

function canvasPoint(renderer, event) {
  const rect = renderer.domElement.getBoundingClientRect();
  return {
    x: (event.clientX - rect.left) / rect.width * 2 - 1,
    y: -(event.clientY - rect.top) / rect.height * 2 + 1,
  };
}

function triangleGeometry(wall) {
  const points = [];
  for (const triangle of wallMeshTriangles(wall)) points.push(...triangle.a, ...triangle.b, ...triangle.c);
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute(points, 3));
  geometry.computeBoundingSphere();
  return geometry;
}

function edgeGeometry(wall) {
  const points = wallLineSegments(wall).flat();
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute(points, 3));
  geometry.computeBoundingSphere();
  return geometry;
}

function download(payload, filename) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)],
    { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url; anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function createWallEditor({ root, camera, renderer, overlay, pickMeshes, requestRender,
  fallbackHeight = () => null, onGizmoDrag = () => {}, notify = () => {} }) {
  const document = root.ownerDocument ?? root;
  const $ = id => root.querySelector(`#${id}`);
  const raycaster = new Raycaster(), pointer = new Vector2();
  const group = new Group();
  group.name = "virtual-wall-editor";
  overlay.add(group);

  const fillMaterial = new MeshBasicMaterial({ color: "#ff7a00", side: DoubleSide, transparent: true,
    opacity: 0.22, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -8, polygonOffsetUnits: -8 });
  const selectedMaterial = new MeshBasicMaterial({ color: "#ffd23f", side: DoubleSide, transparent: true,
    opacity: 0.48, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -9, polygonOffsetUnits: -9 });
  const edgeMaterial = new LineBasicMaterial({ color: "#c45100" });
  const selectedEdgeMaterial = new LineBasicMaterial({ color: "#9b6a00" });
  const previewMaterial = new LineBasicMaterial({ color: "#fff3b0" });

  let track = "", enabled = false, walls = [], selectedIndex = -1, pending = null, pointerDown = null;
  let targetMode = "wall", dragBase = null;
  let meshes = [], edges = [];
  let preview = null;
  const cleanups = [];
  const listen = (target, type, handler, options) => {
    target.addEventListener(type, handler, options);
    cleanups.push(() => target.removeEventListener(type, handler, options));
  };
  const previewGeometry = new BufferGeometry();
  previewGeometry.setAttribute("position", new Float32BufferAttribute([0, 0, 0, 0, 0, 0], 3));
  preview = new Line(previewGeometry, previewMaterial);
  preview.visible = false;
  preview.renderOrder = 20;
  group.add(preview);

  // World-space X/Y/Z arrows for the selected wall (or one of its endpoints).
  const gizmoTarget = new Group();
  gizmoTarget.name = "virtual-wall-gizmo-target";
  const gizmo = new TransformControls(camera, renderer.domElement);
  gizmo.setMode("translate");
  gizmo.setSpace("world");
  gizmo.setSize(0.9);
  const gizmoHelper = gizmo.getHelper ? gizmo.getHelper() : gizmo;
  gizmoHelper.visible = false;
  overlay.add(gizmoTarget);
  overlay.add(gizmoHelper);
  gizmo.addEventListener("dragging-changed", event => {
    onGizmoDrag(!!event.value);
    if (!event.value) { saveDraft(); renderList(); }
  });
  gizmo.addEventListener("objectChange", applyGizmo);

  function status(message, kind = "") {
    const element = $("wallStatus");
    element.textContent = message;
    element.dataset.kind = kind;
    notify(message, kind);
  }

  function draftKey() { return `${DRAFT_PREFIX}${track}`; }

  function saveDraft() {
    try {
      document.defaultView?.localStorage?.setItem(draftKey(),
        JSON.stringify({ version: 1, track, name: $("wallName").value.trim(), walls }));
    } catch { /* private mode or file URL: the server save still works */ }
  }

  function readDraft() {
    try {
      const raw = document.defaultView?.localStorage?.getItem(draftKey());
      if (!raw) return null;
      return normalizeWallDocument(JSON.parse(raw), { track });
    } catch { return null; }
  }

  function clearGroup() {
    for (const mesh of meshes) {
      group.remove(mesh);
      mesh.geometry.dispose();
    }
    for (const line of edges) {
      group.remove(line);
      line.geometry.dispose();
    }
    meshes = []; edges = [];
  }

  function wallPoint(wall, mode) {
    if (mode === "a") return wall.a;
    if (mode === "b") return wall.b;
    return [(wall.a[0] + wall.b[0]) / 2, (wall.a[1] + wall.b[1]) / 2, (wall.a[2] + wall.b[2]) / 2];
  }

  function moved(point, delta) {
    return [point[0] + delta[0], point[1] + delta[1], point[2] + delta[2]];
  }

  function updateWallVisual(index) {
    const wall = walls[index];
    const mesh = meshes[index], line = edges[index];
    if (!wall) return;
    if (mesh) { mesh.geometry.dispose(); mesh.geometry = triangleGeometry(wall); }
    if (line) { line.geometry.dispose(); line.geometry = edgeGeometry(wall); }
  }

  function attachGizmo() {
    dragBase = null;
    if (!enabled || selectedIndex < 0 || selectedIndex >= walls.length) {
      gizmo.detach(); gizmoHelper.visible = false;
      requestRender();
      return;
    }
    const point = wallPoint(walls[selectedIndex], targetMode);
    gizmoTarget.position.set(point[0], point[1], point[2]);
    dragBase = { a: [...walls[selectedIndex].a], b: [...walls[selectedIndex].b], position: [...point] };
    gizmo.attach(gizmoTarget);
    gizmoHelper.visible = true;
    requestRender();
  }

  function applyGizmo() {
    const wall = walls[selectedIndex];
    if (!wall || !dragBase) return;
    const delta = [gizmoTarget.position.x - dragBase.position[0],
      gizmoTarget.position.y - dragBase.position[1], gizmoTarget.position.z - dragBase.position[2]];
    const nextA = targetMode === "b" ? [...wall.a] : moved(dragBase.a, delta);
    const nextB = targetMode === "a" ? [...wall.b] : moved(dragBase.b, delta);
    if (Math.hypot(nextB[0] - nextA[0], nextB[2] - nextA[2]) < 0.05) {
      gizmoTarget.position.set(...dragBase.position);
      return;
    }
    wall.a = nextA;
    wall.b = nextB;
    updateWallVisual(selectedIndex);
    requestRender();
  }

  function setTargetMode(mode) {
    targetMode = ["wall", "a", "b"].includes(mode) ? mode : "wall";
    for (const button of root.querySelectorAll("[data-wall-move]")) {
      const active = button.dataset.wallMove === targetMode;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    }
    attachGizmo();
  }

  function rebuild() {
    clearGroup();
    walls.forEach((wall, index) => {
      const material = index === selectedIndex ? selectedMaterial : fillMaterial;
      const mesh = new Mesh(triangleGeometry(wall), material);
      mesh.userData.wallIndex = index;
      mesh.renderOrder = index === selectedIndex ? 12 : 10;
      group.add(mesh); meshes.push(mesh);
      const line = new LineSegments(edgeGeometry(wall),
        index === selectedIndex ? selectedEdgeMaterial : edgeMaterial);
      line.userData.wallIndex = index;
      line.renderOrder = 13;
      group.add(line); edges.push(line);
    });
    renderList();
    attachGizmo();
    requestRender();
  }

  function renderList() {
    const list = $("wallList");
    list.replaceChildren();
    walls.forEach((wall, index) => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "wall-row" + (index === selectedIndex ? " selected" : "");
      button.textContent = `${index + 1}. ${wallLength(wall).toFixed(1)} m · 高 ${wall.height.toFixed(1)}`;
      button.addEventListener("click", () => { selectedIndex = index; rebuild(); });
      const remove = document.createElement("button");
      remove.type = "button"; remove.className = "wall-delete"; remove.textContent = "删除";
      remove.addEventListener("click", event => {
        event.stopPropagation();
        walls.splice(index, 1);
        if (selectedIndex >= walls.length) selectedIndex = walls.length - 1;
        changed();
      });
      item.append(button, remove);
      list.append(item);
    });
    $("wallCount").textContent = walls.length ? `${walls.length} 段` : "还没有墙";
  }

  function changed() {
    if (selectedIndex >= walls.length) selectedIndex = walls.length - 1;
    saveDraft();
    rebuild();
  }

  function groundPoint(event) {
    const point = canvasPoint(renderer, event);
    pointer.set(point.x, point.y);
    raycaster.setFromCamera(pointer, camera);
    const hits = raycaster.intersectObjects([...pickMeshes.values()], false);
    if (hits.length) return hits[0].point.toArray();
    // Section surfaces leave gaps at jumps; keep the current height so a wall
    // can still span them instead of forcing the click back onto a road mesh.
    const height = pending ? pending[1] : fallbackHeight?.();
    if (!Number.isFinite(height)) return null;
    const hit = new Vector3();
    const plane = new Plane(new Vector3(0, 1, 0), -height);
    if (!raycaster.ray.intersectPlane(plane, hit)) return null;
    return raycaster.ray.origin.distanceTo(hit) < 4000 ? hit.toArray() : null;
  }

  function wallHit(event) {
    const point = canvasPoint(renderer, event);
    pointer.set(point.x, point.y);
    raycaster.setFromCamera(pointer, camera);
    const hit = raycaster.intersectObjects(meshes, false)[0];
    return hit ? hit.object.userData.wallIndex : -1;
  }

  function updatePreview(point) {
    const values = previewGeometry.getAttribute("position");
    values.setXYZ(0, pending[0], pending[1] + 0.04, pending[2]);
    values.setXYZ(1, point[0], point[1] + 0.04, point[2]);
    values.needsUpdate = true;
    preview.visible = enabled;
    requestRender();
  }

  function placeAt(point) {
    if (!pending) {
      pending = point;
      $("wallHint").textContent = "已定第一点。再点一次完成这段墙；断口处按当前高度补点，Esc 取消。";
      updatePreview(point);
      return;
    }
    let wall;
    try {
      wall = wallFromPoints(pending, point, {
        height: Number($("wallHeight").value), thickness: Number($("wallThickness").value),
        id: `w${walls.length + 1}`,
      });
    } catch (error) {
      status(error.message, "error");
      return;
    }
    walls.push(wall);
    pending = null;
    preview.visible = false;
    selectedIndex = walls.length - 1;
    $("wallHint").textContent = "再点一次放下一段；选中后可拖 XYZ 控制杆，Esc 取消当前起点。";
    status(`已放第 ${walls.length} 段，记得保存到地图库。`, "ok");
    changed();
  }

  function pointerDownHandler(event) {
    if (!enabled || event.button !== 0 || gizmo.axis || gizmo.dragging) return false;
    pointerDown = { x: event.clientX, y: event.clientY };
    return true;
  }

  function pointerMoveHandler(event) {
    if (!enabled || !pending || gizmo.axis || gizmo.dragging) return false;
    const point = groundPoint(event);
    if (point) updatePreview(point);
    return false;
  }

  function pointerUpHandler(event) {
    if (!enabled) return false;
    if (gizmo.axis || gizmo.dragging) return true;
    const down = pointerDown; pointerDown = null;
    if (!down || event.button !== 0 || Math.hypot(event.clientX - down.x, event.clientY - down.y) > 5)
      return true;
    const index = wallHit(event);
    if (index >= 0) {
      selectedIndex = index;
      rebuild();
      return true;
    }
    const point = groundPoint(event);
    if (!point) {
      status("请点在路面或当前高度的平面上；路段断口会按已定高度补点。", "error");
      return true;
    }
    placeAt(point);
    return true;
  }

  function keyDownHandler(event) {
    if (!enabled) return false;
    if (event.key === "Escape") {
      pending = null; preview.visible = false;
      $("wallHint").textContent = "点路面放点；选中墙后拖 XYZ 控制杆移动，断口处按当前高度补点。";
      requestRender();
      return true;
    }
    if ((event.key === "Delete" || event.key === "Backspace") && selectedIndex >= 0) {
      walls.splice(selectedIndex, 1);
      pending = null; preview.visible = false;
      changed();
      return true;
    }
    return false;
  }

  async function refreshVariants(selectId = "") {
    let entries = [];
    try {
      const response = await fetch(`api/virtual-walls?track=${encodeURIComponent(track)}`, { cache: "no-store" });
      if (response.ok) entries = (await response.json()).maps ?? [];
    } catch { /* the editor stays usable offline; save reports the real error */ }
    const select = $("wallVariants");
    select.replaceChildren();
    const blank = document.createElement("option");
    blank.value = ""; blank.textContent = entries.length ? "选择已保存的虚拟地图…" : "还没有保存过虚拟地图";
    select.append(blank);
    for (const entry of entries) {
      const option = document.createElement("option");
      option.value = entry.id;
      option.textContent = `${entry.name || entry.slug} · ${entry.count ?? entry.walls?.length ?? 0} 段`;
      select.append(option);
    }
    if (selectId) select.value = selectId;
    return entries;
  }

  async function loadVariant(id) {
    if (!id) return;
    try {
      const response = await fetch(`api/virtual-walls?track=${encodeURIComponent(track)}&id=${encodeURIComponent(id)}`,
        { cache: "no-store" });
      if (!response.ok) throw new Error(`读取失败：HTTP ${response.status}`);
      const entry = await response.json();
      const loaded = normalizeWallDocument(entry, { track });
      walls = loaded.walls;
      selectedIndex = walls.length - 1;
      $("wallName").value = entry.name || entry.slug || "walls";
      pending = null; preview.visible = false;
      $("wallHint").textContent = `已打开 ${entry.name || entry.slug}。修改后“保存”会覆盖同一虚拟地图。`;
      status(`已打开 ${entry.id}`, "ok");
      changed();
      await refreshVariants(entry.id);
    } catch (error) {
      status(error.message, "error");
    }
  }

  async function save() {
    const name = $("wallName").value.trim();
    if (!name) { status("先给这张虚拟地图起个名字。", "error"); return; }
    try {
      const payload = normalizeWallDocument({ track, name, walls }, { track });
      const response = await fetch(`api/virtual-walls?track=${encodeURIComponent(track)}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      const answer = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(answer.error || `保存失败：HTTP ${response.status}`);
      status(`已保存。训练面板里选“${answer.mapId}”即可用这张带墙的图。`, "ok");
      await refreshVariants(answer.id);
    } catch (error) {
      status(error.message, "error");
    }
  }

  function newSet() {
    walls = []; selectedIndex = -1; pending = null; preview.visible = false;
    $("wallName").value = "walls";
    $("wallHint").textContent = "点路面放点；选中墙后拖 XYZ 控制杆移动，断口处按当前高度补点。";
    status("已清空编辑区。原已保存的虚拟地图不会被改动。", "ok");
    changed();
  }

  function exportJson() {
    const name = $("wallName").value.trim() || "walls";
    const payload = normalizeWallDocument({ track, name, walls }, { track });
    download(payload, `${virtualMapId(track, name)}.json`);
    status("已导出 JSON。", "ok");
  }

  async function importJson(file) {
    try {
      const payload = normalizeWallDocument(JSON.parse(await file.text()), { track });
      walls = payload.walls; selectedIndex = walls.length - 1;
      if (payload.name) $("wallName").value = payload.name;
      pending = null; preview.visible = false;
      status(`已导入 ${walls.length} 段墙。`, "ok");
      changed();
    } catch (error) {
      status(`导入失败：${error.message}`, "error");
    }
  }

  function setEnabled(next) {
    enabled = !!next;
    $("wallEditor").hidden = !enabled;
    group.visible = enabled;
    if (!enabled) {
      pending = null; preview.visible = false; selectedIndex = -1;
      rebuild();
    } else {
      $("wallHint").textContent = "点路面放点；选中墙后拖 XYZ 控制杆移动，断口处按当前高度补点。";
      rebuild();
    }
  }

  function reset(nextTrack) {
    track = nextTrack;
    const draft = readDraft();
    walls = draft?.walls ?? [];
    selectedIndex = walls.length - 1;
    pending = null; preview.visible = false;
    $("wallName").value = draft?.name || "walls";
    $("wallHeight").value = "1.6";
    $("wallThickness").value = "0.2";
    $("wallHint").textContent = "点路面放点；选中墙后拖 XYZ 控制杆移动，断口处按当前高度补点。";
    status(draft?.walls?.length ? `已恢复 ${draft.walls.length} 段未保存草稿。` : "还没有放墙。", draft?.walls?.length ? "ok" : "");
    rebuild();
    refreshVariants();
  }

  for (const [id, handler] of [
    ["wallSave", save],
    ["wallNew", newSet],
    ["wallUndo", () => { walls.pop(); pending = null; preview.visible = false; changed(); }],
    ["wallClear", () => { walls = []; pending = null; preview.visible = false; changed(); }],
    ["wallExport", exportJson],
    ["wallImport", () => $("wallFile").click()],
  ]) listen($(id), "click", handler);
  for (const button of root.querySelectorAll("[data-wall-move]"))
    listen(button, "click", () => setTargetMode(button.dataset.wallMove));
  listen($("wallLoad"), "click", () => loadVariant($("wallVariants").value));
  listen($("wallVariants"), "change", event => { if (event.target.value) loadVariant(event.target.value); });
  listen($("wallFile"), "change", event => {
    const file = event.target.files?.[0];
    if (file) importJson(file);
    event.target.value = "";
  });
  for (const id of ["wallHeight", "wallThickness"]) listen($(id), "change", changed);

  return {
    reset, setEnabled,
    isEnabled: () => enabled,
    pointerDown: pointerDownHandler, pointerMove: pointerMoveHandler, pointerUp: pointerUpHandler,
    keyDown: keyDownHandler,
    clear() { walls = []; selectedIndex = -1; pending = null; preview.visible = false; },
    dispose() {
      for (const cleanup of cleanups.splice(0).reverse()) cleanup();
      gizmo.detach();
      gizmo.dispose();
      overlay.remove(gizmoHelper);
      overlay.remove(gizmoTarget);
      clearGroup();
      group.remove(preview);
      previewGeometry.dispose();
      previewMaterial.dispose();
      fillMaterial.dispose(); selectedMaterial.dispose();
      edgeMaterial.dispose(); selectedEdgeMaterial.dispose();
      overlay.remove(group);
    },
  };
}

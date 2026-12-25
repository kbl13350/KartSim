import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { inflateSync } from "node:zlib";
import { y9 } from "../generated/formats.js";
import { FI } from "../generated/library.js";
import { ag } from "../generated/vehicle.js";
import { BoxGeometry, Group, Mesh, Vector3 } from "three";
import { installFakeDom } from "./fake-dom";
import { findMyRoomSceneAssets, MY_ROOM_WALK_SPEED, myRoomWalkStep, myRoomSceneAnchors,
  myRoomSceneFrame, MyRoomSceneView, myRoomStockKartEquipment, myRoomVisibleBounds,
  type MyRoomPose, type MyRoomSceneLibrary } from "./my-room-scene";

const defaultRoom = {
  id: 16, resourceName: "tomb_M01", title: "墓地小屋背景", isDefault: true,
};

test("My Room selects both original 3D assets from the same archive folder", () => {
  const file = (virtualPath: string, sourceName = "myRoom.rho") => ({
    virtualPath, sourceName, bytes: async () => new Uint8Array(),
  });
  const library = { files: [
    file("myRoom_/tomb_M01/track.1s"),
    file("myRoom_/tomb_M01/skydome.1s"),
    file("other_/tomb_M01/track.1s", "track_tomb_M01.rho"),
  ] };
  const assets = findMyRoomSceneAssets(library, defaultRoom);
  assert.equal(assets.track.virtualPath, "myRoom_/tomb_M01/track.1s");
  assert.equal(assets.skydome.virtualPath, "myRoom_/tomb_M01/skydome.1s");
  assert.throws(() => findMyRoomSceneAssets({ files: library.files.slice(0, 1) },
    defaultRoom), /skydome\.1s/);
});

test("小屋八方向行走按屏幕方向定朝向，斜走不加速", () => {
  assert.equal(myRoomWalkStep(0, 0, 0.5), undefined);
  for (const right of [-1, 0, 1]) for (const up of [-1, 0, 1]) {
    if (!right && !up) continue;
    const step = myRoomWalkStep(right, up, 0.5)!;
    const expected = new Vector3(right, 0, -up).normalize();
    const facing = new Vector3(0, 0, 1).applyAxisAngle(new Vector3(0, 1, 0), step.yaw);
    assert.ok(facing.distanceTo(expected) < 1e-9);
    assert.ok(new Vector3(step.dx, 0, step.dz).distanceTo(expected.multiplyScalar(MY_ROOM_WALK_SPEED * 0.5)) < 1e-9);
  }
});

test("小屋换向时人物转身，镜头只平移，松键后保持朝向和构图", () => {
  const dom = installFakeDom();
  try {
    const view = new MyRoomSceneView(document.body, {} as MyRoomSceneLibrary);
    const rider = new Vector3(0, 20.88, 0);
    view.canvas.focus();
    Object.assign(view, {
      avatar: {}, followingPlayer: true, frame: {}, pitch: Math.PI * 0.045, riderGroundY: 20,
      anchors: { rider, parking: new Vector3(-8, 20, 0), minX: -10, maxX: 10, minZ: -10, maxZ: 10 },
    });
    const player = view.playerRoot;
    player.position.copy(rider);
    view["positionCamera"]();
    const direction = view.camera.getWorldDirection(new Vector3());
    const offset = view.camera.position.clone().sub(player.position);
    assert.ok(direction.z < -0.9 && Math.abs(direction.x) < 1e-9);
    const walk = (keys: string[], dx: number, dz: number, yaw: number) => {
      view["heldKeys"].clear();
      for (const key of keys) view["heldKeys"].add(key);
      const start = player.position.clone();
      for (let frame = 0; frame < 30; frame++) {
        view["updateWalk"](1 / 60);
        view["positionCamera"]();
        assert.ok(view.camera.getWorldDirection(new Vector3()).distanceTo(direction) < 1e-9);
        assert.ok(view.camera.position.distanceTo(player.position.clone().add(offset)) < 1e-9);
      }
      assert.ok(player.position.distanceTo(start.add(new Vector3(dx, 0, dz))) < 1e-9);
      assert.ok(Math.abs(player.rotation.y - yaw) < 1e-9);
    };
    walk(["arrowup"], 0, -1.5, Math.PI);
    walk(["s"], 0, 1.5, 0);
    walk(["d"], 1.5, 0, Math.PI / 2);
    walk(["arrowleft"], -1.5, 0, -Math.PI / 2);
    walk(["w", "arrowright"], 1.5 / Math.SQRT2, -1.5 / Math.SQRT2, Math.PI * 0.75);
    walk(["w", "arrowdown"], 0, 0, Math.PI * 0.75);
    walk([], 0, 0, Math.PI * 0.75);

    for (const zoom of [1, 0.7]) {
      view["zoom"] = zoom;
      view["positionCamera"]();
      view.camera.updateMatrixWorld();
      const feet = player.position.clone().setY(20).project(view.camera);
      const head = player.position.clone().setY(21.9).project(view.camera);
      assert.ok(feet.y > -0.8 && head.y < 1 && head.y > feet.y);
    }
    view["avatar"] = undefined;
    view.dispose();
  } finally {
    dom.restore();
  }
});

test("小屋抵墙停步，短按也会同步最终位置和人物朝向", () => {
  const dom = installFakeDom();
  try {
    const view = new MyRoomSceneView(document.body, {} as MyRoomSceneLibrary);
    const poses: MyRoomPose[] = [];
    view.onLocalMove = pose => poses.push(pose);
    view.canvas.focus();
    Object.assign(view, {
      avatar: {}, followingPlayer: true,
      anchors: { rider: new Vector3(), parking: new Vector3(-8, 0, 0),
        minX: -10, maxX: 10, minZ: -2, maxZ: 4 },
    });
    view["heldKeys"].add("arrowup");
    for (let frame = 0; frame < 60; frame++) view["updateWalk"](1 / 60);
    assert.deepEqual(poses.at(-1), { x: 0, y: 0, z: -2, yaw: Math.PI, moving: false });

    view["lastPoseSent"] = performance.now();
    const before = poses.length;
    view["heldKeys"].clear();
    view["heldKeys"].add("a");
    view["updateWalk"](1 / 60);
    view["heldKeys"].clear();
    for (let frame = 0; frame < 15; frame++) view["updateWalk"](1 / 60);
    assert.equal(poses.length, before + 1);
    assert.deepEqual(poses.at(-1), { x: -0.05, y: 0, z: -2, yaw: -Math.PI / 2, moving: false });
    assert.equal(view.playerRoot.rotation.y, -Math.PI / 2);
    view["avatar"] = undefined;
    view.dispose();
  } finally {
    dom.restore();
  }
});

test("parked kart grounding ignores hidden effect meshes", () => {
  const kart = new Group();
  kart.position.set(0, 20.88, 0);
  const body = new Mesh(new BoxGeometry(2, 1, 3));
  body.position.y = 0.5;
  // Hidden kart effects sit far below the body and must not lift the floor offset.
  const effect = new Mesh(new BoxGeometry(112, 112, 49));
  effect.visible = false;
  kart.add(body, effect);
  const bounds = myRoomVisibleBounds(kart);
  assert.ok(Math.abs(bounds.min.y - 20.88) < 1e-6);
  assert.ok(Math.abs(bounds.max.y - 21.88) < 1e-6);
});

test("the shipped default 3D room has original rider and kart anchors", async () => {
  const mirror = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../mirror");
  const index = JSON.parse(inflateSync(await readFile(path.join(mirror,
    "__p3553/archive-index"))).toString("utf8")) as {
      rho: Array<{ name: string; files: Array<{ path: string; dataIndex: number }>;
        blocks: Array<{ index: number; offset: number; storedSize: number;
          processingFlags: number }> }>;
    };
  const archive = index.rho.find(item => item.name === "myRoom.rho")!;
  const file = archive.files.find(item => item.path === "tomb_M01/track.1s")!;
  const block = archive.blocks.find(item => item.index === file.dataIndex)!;
  assert.equal(block.processingFlags, 2);
  const source = await readFile(path.join(mirror, "p3553/myRoom.rho"));
  const model = y9(inflateSync(source.subarray(block.offset,
    block.offset + block.storedSize)));
  assert.equal(model.root.kind, "track");
  const objects = model.root.trackObjects as Array<{ kind: string; name: string }>;
  assert.equal(objects.filter(object => /^rider\d\d$/.test(object.name)).length, 8);
  assert.equal(objects.filter(object => /^parking\d\d$/.test(object.name)).length, 10);
  const frame = myRoomSceneFrame(model);
  assert.ok(frame.target.toArray().every(Number.isFinite));
  assert.ok(frame.distance >= 24);
  const anchors = myRoomSceneAnchors(model);
  assert.ok(Math.abs(anchors.rider.x - 85.11465) < 0.001);
  assert.ok(Math.abs(anchors.parking.x - 78.5838) < 0.001);
  assert.ok(Math.abs(anchors.rider.y - anchors.parking.y) < 0.001);
  assert.ok(anchors.minX < anchors.parking.x && anchors.maxX > anchors.rider.x);
  assert.ok(anchors.minZ < anchors.parking.z && anchors.maxZ > anchors.rider.z);
  for (const spot of [...anchors.backRow, ...anchors.displayParking]) {
    if (!spot) continue;
    assert.ok(spot.x >= anchors.minX && spot.x <= anchors.maxX);
    assert.ok(spot.z >= anchors.minZ && spot.z <= anchors.maxZ);
  }
});

test("ordinary Dao standing and common walking motions alternate steps", async () => {
  const mirror = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../mirror");
  const index = JSON.parse(inflateSync(await readFile(path.join(mirror,
    "__p3553/archive-index"))).toString("utf8")) as {
      rho: Array<{ name: string; files: Array<{ path: string; dataIndex: number }>;
        blocks: Array<{ index: number; offset: number; storedSize: number;
          processingFlags: number }> }>;
    };
  const clip = async (archiveName: string, name: string) => {
    const archive = index.rho.find(item => item.name === archiveName)!;
    const file = archive.files.find(item => item.path === name)!;
    const block = archive.blocks.find(item => item.index === file.dataIndex)!;
    assert.equal(block.processingFlags, 2);
    const source = await readFile(path.join(mirror, `p3553/${archiveName}`));
    return FI(inflateSync(source.subarray(block.offset,
      block.offset + block.storedSize)));
  };
  const [idle, walk] = await Promise.all([
    clip("character_dao.rho", "f10.1s"),
    clip("character_common.rho", "f11.1s"),
  ]);
  const faceMap = (clip: typeof idle): number[] =>
    (clip.root.value as { map: number[] }).map;
  assert.deepEqual(faceMap(idle), [0, 8]);
  assert.deepEqual(faceMap(walk), [0]);
  const motion = new ag(idle, { 3: idle, 4: walk, 5: walk, 8: idle, 9: idle,
    10: idle, 11: idle, 14: idle });
  motion.update(0);
  motion.submitMotion(4);
  for (let time = 100; time <= 700; time += 100) motion.update(time);
  const stepA = motion.update(800);
  const leftA = stepA[16]![0]!;
  const rightA = stepA[20]![0]!;
  motion.update(1000);
  const stepB = motion.update(1200);
  const leftB = stepB[16]![0]!;
  const rightB = stepB[20]![0]!;
  assert.ok((leftA - rightA) * (leftB - rightB) < 0,
    "left and right hips should trade lead positions");
  motion.submitMotion(3);
  motion.update(1400);
  const standing = motion.update(1800);
  assert.ok(Math.abs(standing[18]![0]! - standing[22]![0]!) < 0.01);
});

test("大厅站位：后排直线时在第 4、5 车位前方，特殊小屋站在前厅中心", async () => {
  const { myRoomBackRowStraight, myRoomShowcaseCenter } = await import("./my-room-scene");
  const rider = new Vector3(85, 20, -100);
  const hall = new Vector3(90.5, 20.4, -101.5);
  const row = (points: Array<[number, number, number?] | undefined>) =>
    points.map(point => point && new Vector3(rider.x + point[0], rider.y + (point[2] ?? 0),
      rider.z + point[1]));
  const at = (backRow: Array<Vector3 | undefined>) => {
    const anchors = { rider, hall, backRow };
    return { straight: myRoomBackRowStraight(anchors),
      center: myRoomShowcaseCenter(anchors, 2.5).sub(rider).toArray()
        .map(value => Math.round(value * 100) / 100 + 0) };
  };

  // Most rooms: one row behind the plaza, spots 4 and 5 at x 6 and 9.
  assert.deepEqual(at(row([undefined, [-2.7, -9.2], [0.3, -9.2], [3.1, -9.2], [6, -9.2],
    [9, -9.2, -0.5]])), { straight: true, center: [7.5, 0, -6.7] });
  // Listed right to left still counts as the same row.
  assert.equal(at(row([undefined, undefined, undefined, undefined, [9, -9.2], [6, -9.2]]))
    .straight, true);

  const hallCenter = [5.5, 0, -1.5];
  // A row that turns the back-right corner.
  assert.deepEqual(at(row([undefined, undefined, undefined, undefined, [15.2, -8.4],
    [19, -4.7]])), { straight: false, center: hallCenter });
  // Both spots down the right side.
  assert.deepEqual(at(row([undefined, undefined, undefined, undefined, [18, -2.1],
    [18, 1.1]])), { straight: false, center: hallCenter });
  // The VIP room's raised display shelves.
  assert.deepEqual(at(row([undefined, undefined, undefined, undefined, [16, -8.7, 3],
    [17, -8.7, 3]])), { straight: false, center: hallCenter });
  assert.deepEqual(at([]), { straight: false, center: hallCenter });
});

test("代表卡丁车用原装：不带屋主的颜色、车牌、气球和人物装饰", () => {
  const equipment = { itemIds: { 1: 2, 2: 9, 3: 387, 4: 12, 8: 5, 9: 40, 26: 7, 52: 3, 70: 4 },
    kartSerial: 6, valueAt3E: 0, exceedType: 0, systemKart: undefined };
  const stock = myRoomStockKartEquipment(equipment, { itemId: 580 });
  assert.deepEqual(stock.itemIds, { 1: 0, 2: 0, 3: 580, 4: 0, 8: 0, 9: 0, 26: 0, 52: 0, 70: 0 });
  assert.equal(stock.kartSerial, 0);
  assert.deepEqual(equipment.itemIds[9], 40, "屋主自己的装备不变");
  assert.equal(myRoomStockKartEquipment(equipment, { itemId: 0, systemKey: "practice" }).systemKart,
    "practice");
});

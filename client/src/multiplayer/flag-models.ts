import type { Camera, Object3D } from "three";
import {
  FxModelBank,
  FxSoundBank,
  type FxInstance,
  type ItemFxOps,
  type FxAudioContext,
} from "../item/item-fx-assets";
import type { ArenaVector as Point, FlagState } from "./rotation-rules";

const flagPath = "item/teamFlag/";
const portal = "stage_/flagTeamGame/portal/portal_";
const sounds = [
  "sound_/fx/item/teamFlag/eaten.ogg",
  "sound_/fx/item/teamFlag/drop.ogg",
  "sound_/fx/etc/flag_timewarn.flac",
] as const;

export interface FlagFrame {
  now: number;
  serverTime: number;
  remaining: number;
  self: string;
  team?: number;
  camera: Camera;
  pose: (id: string) => { position: Point; forward?: Point } | undefined;
}

/** The flag, carrier, pickup, portals and direction indicator all use the original scene controllers. */
export class FlagModels {
  private readonly copies = new Map<string, FxInstance>();
  private lastSeq = -1;
  private holder = "";
  private pickupUntil = 0;
  private warned = false;
  private portalUntil = 0;
  private scores = [0, 0];
  private scored = 0;
  private constructor(
    private models: FxModelBank<unknown>,
    private audio: FxSoundBank<unknown>,
  ) {}
  static async load(
    library: unknown,
    map: { environment: unknown; stageBinding: unknown },
    audio: FxAudioContext,
    ops: ItemFxOps<unknown>,
    team: boolean,
  ) {
    const bank = new FxModelBank(library, map.environment, map.stageBinding, ops);
    const fx = new FlagModels(bank, new FxSoundBank(library, audio, ops));
    const stage = team ? "stage_/flagTeamGame/" : "stage_/flagIndiGame/";
    const files: Record<string, string> = {
      stay: flagPath + "zoneFlag",
      drop: flagPath + "GreenFlag",
      hang: flagPath + "GreenFlag_kart",
      eat: flagPath + "fired01",
      arrow: stage + "arrow",
      up: stage + "arrow/arrowup",
    };
    if (team)
      Object.assign(files, {
        red: portal + "red_0",
        blue: portal + "blue_0",
        scoreRed: portal + "red_1",
        scoreBlue: portal + "blue_1",
      });
    try {
      await Promise.all([
        bank.load(
          Object.entries(files).map(([key, file]) => ({ key, path: file + ".1s", lifeMs: 0, preload: 1 })),
        ),
        fx.audio.load(sounds),
      ]);
      for (const [key, pool] of bank.pools) {
        const copy = pool.acquire();
        if (!copy) throw Error("夺旗赛模型加载失败 " + key);
        fx.copies.set(key, copy);
      }
      return fx;
    } catch (e) {
      fx.dispose();
      throw e;
    }
  }
  attach(group: Object3D) {
    group.add(this.models.root);
  }
  update(f: FlagState, frame: FlagFrame) {
    const { now, serverTime, self, camera, pose, team, remaining } = frame;
    const active = new Set<string>();
    const show = (name: string, p: Point, forward?: Point, offset = 0, scale = 1) => {
      const copy = this.copies.get(name);
      if (!copy) return;
      active.add(name);
      const { mount, scene } = copy;
      if (!mount.visible) {
        scene.reset(now);
        scene.playControllers?.(now, 0);
      }
      const yaw = forward ? Math.atan2(forward.x, forward.z) : 0;
      mount.position.set(p.x, p.y + offset, p.z);
      mount.rotation.set(0, yaw, 0);
      mount.scale.setScalar(scale);
      mount.updateMatrix();
      mount.visible = true;
      scene.update(now, camera, innerWidth, innerHeight);
    };
    if (this.lastSeq !== f.sequence) {
      if (f.holder && f.holder !== this.holder) {
        this.pickupUntil = now + 500;
        this.audio.play(sounds[0], 1, 0, false);
      }
      if (!f.holder && f.dropAt && this.holder) this.audio.play(sounds[1], 1, 0, false);
      for (let i = 0; i < 2; i++)
        if (f.scores[i]! > this.scores[i]!) {
          this.scored = i + 1;
          this.portalUntil = now + 1800;
        }
      this.scores = f.scores;
      this.lastSeq = f.sequence;
      this.holder = f.holder;
    }
    if (remaining > 10000) this.warned = false;
    else if (remaining > 0 && !this.warned) {
      this.warned = true;
      this.audio.play(sounds[2], 1, 0, false);
    }
    const carrier = f.holder ? pose(f.holder) : undefined;
    if (f.gameType === 7) {
      show("red", f.goals[0]);
      show("blue", f.goals[1]);
      if (now < this.portalUntil)
        show(this.scored === 1 ? "scoreRed" : "scoreBlue", f.goals[this.scored - 1]!);
    }
    if (carrier) {
      // The 1s pole is modelled in the same basis as its kart. Keep the
      // near-camera cloth off the driver's line of sight.
      const dir = carrier.forward ?? { x: 0, y: 0, z: 1 };
      show(
        "hang",
        { x: carrier.position.x + dir.z * 0.9, y: carrier.position.y, z: carrier.position.z - dir.x * 0.9 },
        dir,
        0.45,
        0.43,
      );
      if (now < this.pickupUntil) show("eat", carrier.position);
    } else if (!f.holder && serverTime >= f.readyAt) {
      show(f.dropAt ? "drop" : "stay", f.position);
    }
    const toGoal = team && f.holder === self ? f.goals[team - 1] : undefined;
    const target = toGoal ?? (f.holder === self ? undefined : (carrier?.position ?? f.position));
    const local = pose(self)?.position;
    if (local && target) {
      const dx = target.x - local.x,
        dz = target.z - local.z;
      if (Math.hypot(dx, dz) > 6) {
        const heading = { x: dx, y: 0, z: dz };
        const front = pose(self)?.forward;
        show(
          "arrow",
          { x: local.x + (front?.x ?? 0) * 3, y: local.y, z: local.z + (front?.z ?? 0) * 3 },
          heading,
          3.2,
          0.32,
        );
        show("up", target, undefined, (carrier ? 8 : 13) + Math.sin(now / 320));
      }
    }
    for (const [key, copy] of this.copies) if (!active.has(key)) copy.mount.visible = false;
  }
  dispose() {
    this.models.dispose();
    this.audio.dispose();
    this.copies.clear();
  }
}

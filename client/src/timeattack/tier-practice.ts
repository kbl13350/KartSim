import { tierChannel, tiers, type TierMode } from "../multiplayer/tier-rules";
import { findTrackChoice } from "../resources/track-duplicates";
import type { StoryRaceRequest } from "../story/story-race";
import type { ReadyHomeController } from "./ready-home";
import type { ReadyMultiplayerController } from "./ready-multiplayer";

// Run the selected course outside the ranked queue. The practice must not
// submit a placement, consume a match, or overwrite the current time trial.
export async function startTierPractice(controller: ReadyHomeController, id: string, mode: TierMode) {
  const mp = controller as unknown as ReadyMultiplayerController;
  const { host } = controller;
  const library = host.getLibrary(),
    previous = host.getSelection(),
    options = host.getReadyOptions(),
    lobby = mp.multiplayer;
  if (!library || !previous || !lobby || !tiers.games[mode].levels.some((ids) => ids.includes(id))) return;
  const track = findTrackChoice(await library.timeAttackTrackCatalog(), id);
  if (!track) throw Error("当前资源不包含该赛道");
  if (
    controller.disposed ||
    lobby !== mp.multiplayer ||
    !(await lobby.leaveRoom("single-player")) ||
    controller.disposed ||
    lobby !== mp.multiplayer
  )
    return;
  const random = controller.activeRandomGroup;
  controller.activeRandomGroup = undefined;
  controller.randomTrackSession.selectGroup(undefined);
  mp.closeMultiplayer(false);
  const restore = () => {
    controller.activeRandomGroup = random;
    controller.randomTrackSession.selectGroup(random?.id);
    host.setSelection(previous);
    host.setReadyOptions(options);
  };
  let returned = false;
  const story: StoryRaceRequest = {
    ghosts: [],
    restore,
    judge: () => true,
    onReturn() {
      if (!controller.disposed && !returned) {
        returned = true;
        void controller.openMultiplayer(tierChannel(mode), mode);
      }
    },
  };
  await controller.startRaceFromReady(
    { ...previous, mapPath: track.path, trackId: track.id, story },
    { ...options, version: "国服", speed: 7, settingSpeed: 7, booster: 0, showGhost: false },
  );
  if (!controller.disposed && !returned && host.shell.current === "Ready") {
    restore();
    await controller.openMultiplayer(tierChannel(mode), mode);
  }
}

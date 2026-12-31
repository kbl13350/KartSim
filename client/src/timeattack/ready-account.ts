import { AccountServiceError } from "../account/account-api";
import { deleteAccount, deleteKart, managedKarts } from "../account/account-management";
import { LOCAL_PROFILE_OWNER_KEY } from "../account/account-profile";
import { accountProfileSync, activeBrowserSession } from "../account/account-runtime";
import { currentAccountSession } from "../account/account-session";
import { leaveDeletedAccount, logoutAccount } from "../app/account-startup";
import { Cr, xw } from "../generated/formats.js";
import { E20, GI, p5 } from "../generated/library.js";
import { tr } from "../i18n/locale";
import { loadLocalRiderNickname, saveLocalRiderNickname } from "../multiplayer/account-local-state";
import { openAccountPanel, type AccountPanelHandle } from "../ui/account-panel";
import { LOCAL_PROFILE_KEY, parseLocalProfile, type LocalProfile } from "../ui/local-profile";
import { openDeleteAccount, openKartManager, openLocalRider } from "../ui/rider-management";
import type { ReadyHomeController } from "./ready-home";

/** A signed-out local rider has a name but no private vehicle inventory. */
export function openHomeAccountPanel(controller: ReadyHomeController): void {
  if (controller.accountPanel) return;
  const host = controller.host;
  const session = activeBrowserSession();
  const closed = () => { controller.accountPanel = undefined; };
  if (!session) {
    if (currentAccountSession()) return;
    controller.accountPanel = openLocalRider(loadLocalRiderNickname(() => localStorage), name => {
      if (currentAccountSession()) throw new AccountServiceError("LOGIN_REQUIRED");
      saveLocalRiderNickname(name, () => localStorage);
      if (loadLocalRiderNickname(() => localStorage) !== name) throw new AccountServiceError("LOCAL_SAVE_FAILED");
      host.setLocalNickname?.(name);
      controller.activeHome?.lobby.setAccount({ riderName: name, level: 1,
        wallet: { coupon: 0, lucci: 0, koin: 0 } });
    }, closed);
    return;
  }

  let child: AccountPanelHandle | undefined;
  const done = () => { child = undefined; };
  function canManage() {
    if (!controller.accountPanel || activeBrowserSession() !== session)
      throw new AccountServiceError("LOGIN_REQUIRED");
    if (controller.multiplayer || controller.multiplayerOpening || host.shell.started)
      throw new AccountServiceError("ACCOUNT_IN_USE");
  }
  controller.accountPanel = openAccountPanel({
    document: host.root.ownerDocument,
    session,
    logoutBlocked: () => controller.multiplayer || controller.multiplayerOpening
      ? tr("正在多人游戏中，请先离开房间和比赛再退出登录。") : undefined,
    onLogout: () => logoutAccount(host.root),
    onClose: () => { child?.close(); closed(); },
    onActivate: () => host.getInterfaceAudio()?.playClick(),
    onDeleteAccount: () => {
      const username = session.summary()?.account.username;
      if (!username || child) return;
      child = openDeleteAccount(username, async (name, password) => {
        canManage();
        await deleteAccount(session, name, password);
        controller.accountPanel?.close();
        await leaveDeletedAccount(host.root, session);
      }, done);
    },
    onManageKarts: () => {
      if (child) return;
      let catalog: readonly unknown[] = [];
      const entries = () => managedKarts(session, host.getProfile() as LocalProfile, catalog);
      child = openKartManager({
        onClose: done,
        async load() {
          canManage();
          const [data] = await Promise.all([host.getLibrary()?.timeAttackGarageCatalog(), session.refresh()]);
          catalog = data?.karts ?? [];
          return entries();
        },
        remove: kart => deleteKart(session, kart, {
          async settleProfile() {
            canManage();
            return await accountProfileSync()?.settled() ?? false;
          },
          current() {
            canManage();
            return entries().find(item => item.itemId === kart.itemId);
          },
          applyProfile(document) {
            canManage();
            // Replace the old build/favorites in memory and in the cache without sending a PUT.
            const next = parseLocalProfile(JSON.stringify(document), {
              normalizeGarage: E20, validateGarage: GI, garageKart: p5, systemKarts: Cr, resolveVariant: xw,
            });
            host.setProfile(next);
            if (localStorage.getItem(LOCAL_PROFILE_OWNER_KEY) === session.summary()?.account.username)
              localStorage.setItem(LOCAL_PROFILE_KEY, JSON.stringify(next));
          },
        }),
      });
    },
  });
}

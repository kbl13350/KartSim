import { AccountServiceError, errorCode } from "./account-api";
import { fetchAccountProfile } from "./account-profile";
import { CATEGORY } from "./ownership";
import type { BrowserAccountSession } from "./browser-session";
import type { LocalProfile } from "../ui/local-profile";
import { tr } from "../i18n/locale";
import { accountErrorMessages } from "../multiplayer/account-ui-support";

export interface KartEntry {
  itemId: number;
  title: string;
  quantity: number;
  protected: boolean;
}

type Session = Pick<BrowserAccountSession, "summary" | "inventory" | "serverNow" | "requestJson" | "refresh">;

export function managedKarts(session: Session, profile: LocalProfile, catalog: readonly unknown[]): KartEntry[] {
  const names = new Map<number, string>();
  for (const item of catalog) {
    const kart = item as { itemId?: number; title?: string } | undefined;
    if (typeof kart?.itemId === "number" && kart.title) names.set(kart.itemId, kart.title);
  }
  const protectedIds = new Set([profile.equipment.itemIds[CATEGORY.kart],
    ...profile.lockedItems.map(item => item.itemId),
    ...(profile.myRoom.displayKarts ?? []).map(item => item.itemId)]);
  const now = session.serverNow();
  return session.inventory().filter(item => item.category === CATEGORY.kart && item.itemId > 0 &&
    item.quantity > 0 && (item.expiresAt === null || item.expiresAt > now)).map(item => ({
      itemId: item.itemId, quantity: item.quantity,
      title: names.get(item.itemId) ?? tr("车辆 #{id}", { id: String(item.itemId) }),
      protected: protectedIds.has(item.itemId),
    }));
}

async function post(session: Session, path: string, fields: Record<string, string | number>): Promise<void> {
  const answer = await session.requestJson(path, {
    method: "POST", body: JSON.stringify({ ...fields, confirm: "DELETE" }),
  });
  if ((answer as {ok?: unknown} | null)?.ok !== true) throw new AccountServiceError("UNCONFIRMED_CHANGE");
}

/** The account name must be retyped, and must still belong to this session. */
export async function deleteAccount(session: Session, username: string, password: string): Promise<void> {
  if (!username || username !== session.summary()?.account.username)
    throw new AccountServiceError("INVALID_CONFIRMATION");
  if (!password) throw new AccountServiceError("INVALID_CREDENTIALS");
  await post(session, "/api/account/delete", { username, password });
}

/** Do not replay a deletion after a failed read. Its outcome and the refresh are distinct. */
export async function deleteKart(session: Session, kart: KartEntry, options: {
  settleProfile(): Promise<boolean>;
  current(): KartEntry | undefined;
  applyProfile(document: Record<string, unknown>): void;
}): Promise<"deleted" | "reload"> {
  if (!await options.settleProfile()) throw new AccountServiceError("PROFILE_PENDING");
  const current = options.current();
  if (!current || current.itemId !== kart.itemId || current.quantity !== kart.quantity)
    throw new AccountServiceError("GARAGE_CHANGED");
  if (current.protected || current.itemId <= 0) throw new AccountServiceError("KART_PROTECTED");
  await post(session, "/api/inventory/delete-kart", { itemId: current.itemId, quantity: current.quantity });
  try {
    const [profile] = await Promise.all([fetchAccountProfile(session), session.refresh()]);
    if (!profile) return "reload";
    options.applyProfile(profile);
    return "deleted";
  } catch {
    return "reload";
  }
}

const errors: Record<string, string> = {
  LOCAL_SAVE_FAILED: "无法保存本地昵称，请允许浏览器存储。",
  ACCOUNT_IN_USE: "请先退出联机模式，并确认家园内没有访客。",
  INVALID_CONFIRMATION: "请输入当前登录的账号名。",
  INVALID_CREDENTIALS: "账号名或密码不正确。",
  ACCOUNT_PROTECTED: "受保护的账号不能删除。",
  ACCOUNT_LINKED: "请先处理车队、情侣关系或待领取的赠礼。",
  KART_PROTECTED: "基础、已装备、锁定、展示或探险中的车辆不能删除。",
  GARAGE_CHANGED: "车辆数量已变化，请重新打开车辆管理。",
  PROFILE_PENDING: "档案尚未同步，车辆未删除。请稍后重试。",
  UNCONFIRMED_CHANGE: "未收到操作结果，请重新登录后核对。",
};
export function managementError(error: unknown): string {
  const code = errorCode(error) ?? "";
  return tr(errors[code] ?? accountErrorMessages[code] ?? "暂时无法完成操作，请稍后重试。");
}

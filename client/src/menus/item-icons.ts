import type { AccountSession } from "../account/account-session";
import { fetchShopCatalog } from "../shop/shop-api";
import { x1 } from "../generated/formats.js";
import { attribute, type Node } from "../ui/bml-kit";
import { createItemPictures, SHOP_PREVIEW_CATEGORIES } from "../timeattack/shop-preview";
import { ImageCache, type BmlLibrary, type Texture } from "../ui/bml-kit";

/**
 * Pictures of rewards in the 奖励箱 cards and the 任务 reward slots: the
 * release currency icons (stage_mqShop common_icon_*), the gacha and
 * treasure-hunt material icons, emblem icons (etc_/emblem/<id>_51) and the
 * shop's garage snapshots of catalog items (karts, characters…). Undefined
 * until loaded; `changed` runs when one arrives.
 */

export interface RewardLike {
  category: number;
  itemId: number;
  currency?: string;
  emblem?: number;
}

const CURRENCY_ICONS: Record<string, string> = { lucci: "common_icon_lucci", koin: "common_icon_koin",
  coupon: "common_icon_cash" };

/** Categories the garage snapshot renderer draws (shop-preview SHOP_PREVIEW_CATEGORIES' kinds). */
// Many event rewards are deliberately absent from the shop catalog.
// Read the same internal names as the garage, never derive a path from a display name.
const modelTags = new Map(Object.entries({character:1,color:2,kart:3,plate:4,slotChanger:7,goggle:8,
  balloon:9,headBand:11,headPhone:12,upgradeKit:14,handGearL:16,uniform:18,bonusCard:19,decal:20,pet:21,card:23,lottery:24,
  aura:26,skidMark:27,roomCard:28,lucciItem:29,specialKit:30,ridColor:31,rpLucciBonus:32,material:34,tune:38,
  enchantProtect:49,flyingPet:52,enchantProtect2:53,money:56,goItemSkinCard:58,partsPiece:67,dye:70,
  slotBg:71,partsEngine12:72,partsHandle12:73,partsWheel12:74,partsBooster12:75,partsBoosterEffect12:78,ethisItem:79}));
const models = new WeakMap<object,Promise<Map<string,string>>>();
export function itemModelNames(library:BmlLibrary) {
  let promise=models.get(library);
  if(!promise){
    promise=(async()=>{
      const file=library.canonicalCandidates("etc_/itemTable.kml")[0];
      const result=new Map<string,string>();
      if(!file)return result;
      const table=x1(await file.bytes()).root as Node;
      for(const item of table.children){
        const category=modelTags.get(item.name),id=attribute(item,"id"),name=attribute(item,"name");
        if(category&&id&&name)result.set(category+":"+id,name);
      }
      return result;
    })();
    models.set(library,promise);
    promise.catch(()=>models.delete(library));
  }
  return promise;
}

function materialIcon(item: RewardLike): [string[], string] | undefined {
  if (item.category === 34 && (item.itemId === 883 || item.itemId === 884)) return [["stage_/treasureHunt"], "newgacha_goodsicon_1"];
  if (item.category === 34 && item.itemId === 834) return [["stage_/treasureHunt"], "newgacha_goodsicon_2"];

  return undefined;
}

export class ItemIcons {
  private readonly images: ImageCache;
  private pictures?: ReturnType<typeof createItemPictures>;
  private catalog?: Promise<Map<string, string>>;
  private readonly abort = new AbortController();
  private readonly snapshots = new Map<string, Texture>();
  private readonly requested = new Set<string>();
  private disposed = false;

  constructor(private readonly library: BmlLibrary, private readonly session: AccountSession | undefined,
    private readonly changed: () => void) {
    this.images = new ImageCache(library, changed);
  }

  icon(item: RewardLike): Texture | undefined {
    if (item.emblem) return this.images.path(`etc_/emblem/${item.emblem}_51.png`);
    if (item.currency === "rp") return this.images.path("stage_/common/RP.png");
    if (item.currency) {
      const name = CURRENCY_ICONS[item.currency];
      return name ? this.images.named(["stage_/mqShop"], name) : undefined;
    }
    if (item.category === 77) return this.images.path(`stuff2_/parts/partsTailLamp12_${item.itemId}.png`);
    const material = materialIcon(item);
    if (material) return this.images.named(material[0], material[1]);
    if (!SHOP_PREVIEW_CATEGORIES.has(item.category) || item.itemId <= 0) return undefined;
    const key = `${item.category}:${item.itemId}`;
    return this.snapshots.get(key) ?? this.requestPicture(key, item);
  }

  private requestPicture(key: string, item: RewardLike): undefined {
    if (this.requested.has(key) || this.disposed) return undefined;
    this.requested.add(key);
    void itemModelNames(this.library).then(async items => {
      const internalId = items.get(key) ?? (this.session && (await this.catalogItems()).get(key));
      if (!internalId || this.disposed) return;
      try { this.pictures ??= createItemPictures(this.library); } catch { return; }
      const canvas = await this.pictures.picture(item.category, item.itemId, internalId, this.abort.signal);
      if (!canvas || this.disposed) return;
      this.snapshots.set(key, { image: canvas, width: canvas.width, height: canvas.height });
      this.changed();
    }).catch(() => undefined);
    return undefined;
  }

  private catalogItems(): Promise<Map<string, string>> {
    this.catalog ??= fetchShopCatalog(this.session as never).then(catalog => new Map(catalog.items.map(item =>
      [`${item.category}:${item.itemId}`, item.internalId]))).catch(() => new Map());
    return this.catalog;
  }

  dispose(): void {
    this.disposed = true;
    this.abort.abort();
    try { this.pictures?.dispose(); } catch { /* Pictures are optional. */ }
    this.pictures = undefined;
  }
}

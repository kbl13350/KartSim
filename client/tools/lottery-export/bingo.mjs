// Current multi-board BINGO2 data. The release keeps the reward sets in
// bingoGachaSet.xml, its two probability tables in bingoGacha.xml and each
// board's mileage threshold in lotteryMileage.xml. Do not use the expired
// single-board bingoGacha rewardSet or the separate Mr.Black bingoReward.
const attr = (node, name) => node?.attributes.find(entry => entry.name === name)?.value;
const child = (node, name) => node?.children.find(entry => entry.name === name);
const integer = raw => /^\d+$/.test(raw ?? "") && Number.isSafeInteger(Number(raw)) ? Number(raw) : undefined;
const positive = raw => { const value = integer(raw); return value > 0 ? value : undefined; };

/**
 * Original field values, without assigning an unproven probability meaning.
 * The CN BML has 25 cells; White_1..50/Red_1..50 are the number sprites.
 * numberChangeItemId is deliberately absent: no source table identifies it,
 * and the current CN window no longer contains the legacy change-card button.
 */
export function bingoRows(setRoot, probabilityRoot, mileageRoot, { stocks, items, lotteries, problem }) {
  if (setRoot.name !== "bingoGachaSet") throw new Error(`bingoGachaSet.xml root is ${setRoot.name}`);
  if (probabilityRoot.name !== "bingoGacha") throw new Error(`bingoGacha.xml root is ${probabilityRoot.name}`);
  if (mileageRoot.name !== "lotteryMileage") throw new Error(`lotteryMileage.xml root is ${mileageRoot.name}`);
  const content = child(setRoot, "content");
  const eventId = positive(attr(content, "eventId"));
  const lotteryItemId = positive(attr(content, "lotteryItemId"));
  if (!eventId || !lotteryItemId) problem("bingo: content needs eventId and lotteryItemId");
  const knownLotteries = new Set(lotteries.map(row => row.itemId));
  if (!knownLotteries.has(lotteryItemId)) problem(`bingo: lottery ${lotteryItemId} is not exported`);
  if (!items.get(`24:${lotteryItemId}`)?.count) problem(`bingo: material 24:${lotteryItemId} is not a count item`);
  const mileages = mileageRoot.children.filter(row => row.name === "lottery" &&
    attr(row, "type") === "bingoSet" && positive(attr(row, "itemId")) === lotteryItemId);
  if (mileages.length !== 1) problem(`bingo ${lotteryItemId}: expected one bingoSet mileage row`);
  const mileage = mileages[0];
  const eventItemId = positive(attr(mileage, "eventItemId"));
  if (eventItemId && (!knownLotteries.has(eventItemId) || !items.get(`24:${eventItemId}`)?.count))
    problem(`bingo: event material 24:${eventItemId} is not an exported count lottery`);
  const thresholds = new Map();
  for (const prize of mileage?.children ?? []) {
    if (prize.name !== "prize") continue;
    const setId = positive(attr(prize, "setId")), points = positive(attr(prize, "points"));
    if (!setId || !points || thresholds.has(setId)) problem(`bingo mileage: invalid or repeated set ${setId}`);
    else thresholds.set(setId, points);
  }
  const stockId = (raw, label) => {
    const id = positive(raw);
    if (!id || !stocks.get(id)?.items.length) problem(`${label}: stock ${raw} is absent or empty`);
    return id;
  };
  const weightedRewards = (reward, level, label) => {
    const rows = (child(reward, level)?.children ?? []).filter(row => row.name === "reward").map(row => {
      const id = stockId(attr(row, "id"), `${label} ${level}`), weight = integer(attr(row, "prob"));
      if (weight === undefined) problem(`${label} ${level}: invalid reward weight ${attr(row, "prob")}`);
      return { stockId: id, weight };
    });
    if (!rows.some(row => row.weight > 0)) problem(`${label} ${level}: no positive-weight reward`);
    if (new Set(rows.map(row => row.stockId)).size !== rows.length) problem(`${label} ${level}: repeated reward stock`);
    return rows;
  };
  const sets = (child(setRoot, "setRewardList")?.children ?? []).filter(row => row.name === "set").map(row => {
    const id = positive(attr(row, "id")), label = `bingo set ${attr(row, "id")}`;
    if (!id) problem(`${label}: invalid id`);
    const reward = child(row, "reward");
    const replaceStockId = stockId(attr(child(reward, "replaceReward"), "stockId"), `${label} replacement`);
    const completeStockIds = (child(reward, "completeReward")?.children ?? []).filter(row => row.name === "stock")
      .map(row => stockId(attr(row, "id"), `${label} completion`));
    if (!completeStockIds.length) problem(`${label}: no completion rewards`);
    const mileagePoints = thresholds.get(id);
    if (!mileagePoints) problem(`${label}: no mileage threshold`);
    return { id, replaceStockId, completeStockIds, level1: weightedRewards(reward, "lv1", label),
      level2: weightedRewards(reward, "lv2", label), mileagePoints };
  });
  if (!sets.length || new Set(sets.map(set => set.id)).size !== sets.length) problem("bingo: empty or duplicate sets");
  for (const id of thresholds.keys()) if (!sets.some(set => set.id === id)) problem(`bingo mileage: missing set ${id}`);
  const probabilities = name => {
    const rows = (child(probabilityRoot, name)?.children ?? []).filter(row => row.name === "prob")
      .map(row => integer(attr(row, "val")));
    if (rows.length !== 25 || rows.some(value => value === undefined || value > 10000))
      problem(`bingo ${name}: expected 25 values in 0..10000`);
    return rows;
  };
  return { eventId, lotteryItemId, ...(eventItemId ? { eventItemId } : {}),
    duplicateProbs: probabilities("duplicateProbs"), numberChangeProbs: probabilities("duplicateProbsNumberChange"),
    numberChangeEnabled: attr(child(probabilityRoot, "duplicateProbsNumberChange"), "enable") === "true",
    sets: sets.sort((a, b) => a.id - b.id) };
}

export function bingoStockIds(bingo) {
  return bingo.sets.flatMap(set => [set.replaceStockId, ...set.completeStockIds,
    ...set.level1.map(row => row.stockId), ...set.level2.map(row => row.stockId)]);
}

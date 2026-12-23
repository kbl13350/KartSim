package store_test

import (
	"context"
	"encoding/json"
	"fmt"
	"reflect"
	"sync"
	"testing"

	"kartsim/internal/data/datatest"
	"kartsim/internal/data/lottery"
	"kartsim/internal/data/store"
)

type firstBingoChoice struct{}

func (firstBingoChoice) Int64N(int64) int64 { return 0 }

// All successful fixture draws activate the first unmarked cell. Base lottery
// rewards stack, so owning a permanent prize cannot randomly stop this test.
func bingoData(t *testing.T, threshold int) *lottery.Data {
	t.Helper()
	var raw map[string]any
	if err := json.Unmarshal([]byte(testLottery), &raw); err != nil {
		t.Fatal(err)
	}
	raw["lotteries"] = []map[string]any{
		{"itemId": 900, "name": "测试宝石", "key": 901, "sets": []int{10}},
		{"itemId": 902, "name": "[活动]测试宝石", "key": 901, "sets": []int{10}},
	}
	raw["rewardSets"] = []map[string]any{{"id": 10, "rewards": []map[string]int{{"stockId": 3, "weight": 1}}}}
	raw["mileage"] = []any{}
	probabilities := make([]int, 25)
	for i := range probabilities {
		probabilities[i] = 10000
	}
	sets := []lottery.BingoSet{}
	for _, id := range []int{1, 2} {
		sets = append(sets, lottery.BingoSet{ID: id, ReplaceStockID: 4,
			CompleteStockIDs: []int{1}, Level1: []lottery.BingoWeight{{StockID: 6, Weight: 1}},
			Level2: []lottery.BingoWeight{{StockID: 7, Weight: 1}}, MileagePoints: threshold})
	}
	raw["bingo"] = lottery.Bingo{EventID: 16, LotteryItemID: 900, EventItemID: 902,
		DuplicateProbs: probabilities, NumberChangeProbs: probabilities, Sets: sets}
	encoded, err := json.Marshal(raw)
	if err != nil {
		t.Fatal(err)
	}
	data, err := lottery.Parse(encoded)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func TestBingoCardClaimsAndReplay(t *testing.T) {
	db := datatest.MySQL(t)
	st, data, ctx := newGrantlessStore(db), bingoData(t, 100), context.Background()
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	giveItems(t, db, id, map[[2]int]int{{24, 900}: 30, {24, 902}: 1, {24, 901}: 40})
	state := func() *store.BingoProgress {
		t.Helper()
		out, err := st.BingoState(ctx, id, data, firstBingoChoice{}, 1000)
		if err != nil {
			t.Fatal(err)
		}
		return out
	}
	action := func(request, mode string, set int) (store.DrawResult, error) {
		return st.BingoChange(ctx, store.BingoAction{AccountID: id, RequestID: request, Mode: mode, SetID: set, Data: data, Rand: firstBingoChoice{}, Now: 1000})
	}
	draw := func(request string, item, count int) store.DrawResult {
		t.Helper()
		row, _ := data.Lottery(item)
		out, err := st.Gacha(ctx, store.GachaDraw{AccountID: id, RequestID: request, Count: count, Data: data, Lottery: row, Rand: firstBingoChoice{}, Now: 1000})
		if err != nil {
			t.Fatal(err)
		}
		return out
	}
	initial := state()
	if initial.Round != 1 || initial.Marked != 0 || initial.Points != 0 || len(initial.Numbers) != 25 {
		t.Fatalf("initial %+v", initial)
	}
	selected, err := action("select-two", "select", 2)
	if err != nil {
		t.Fatal(err)
	}
	if selected.Bingo.SetID != 2 || selected.Bingo.Round != 2 {
		t.Fatalf("select %+v", selected.Bingo)
	}
	same, err := action("select-same", "select", 2)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(same.Bingo, selected.Bingo) {
		t.Fatal("same gift rerolled card")
	}
	_, err = action("too-early", "board", 0)
	expectCode(t, err, "BINGO_NOT_READY")
	event := draw("event", 902, 1)
	if event.Bingo.Points != 0 || event.Bingo.Marked != 1 || event.Draws[0].Bingo.Number != 1 {
		t.Fatalf("event %+v", event)
	}
	_, err = action("locked", "select", 1)
	expectCode(t, err, "BINGO_BOARD_LOCKED")
	var fifth store.DrawResult
	for i := 2; i <= 5; i++ {
		fifth = draw(fmt.Sprintf("regular-%d", i), 900, 1)
	}
	if fifth.Bingo.Points != 4 || fifth.Bingo.Rewarded != 1 || len(fifth.Prizes) != 1 ||
		!reflect.DeepEqual(fifth.Draws[0].Bingo.Lines, []int{0}) || inventoryRow(t, db, id, 34, 5006).quantity != 3 {
		t.Fatalf("first line %+v", fifth)
	}
	if !reflect.DeepEqual(state(), fifth.Bingo) {
		t.Fatal("refresh lost board")
	}
	draw("middle-ten", 900, 10)
	full := draw("last-ten", 900, 10)
	if full.Bingo.Marked != lottery.BingoFullMask || full.Bingo.Rewarded != 4095 || full.Bingo.Points != 24 ||
		inventoryRow(t, db, id, 34, 5006).quantity != 30 || full.Wallet.Koin != 5 {
		t.Fatalf("full %+v", full)
	}
	// Two diagonal pet prizes: the second uses the replacement, not a duplicate.
	if row := inventoryRow(t, db, id, 21, 5005); row.quantity != 1 {
		t.Fatalf("diagonal %+v", row)
	}
	stopped := draw("blocked-full", 900, 10)
	if len(stopped.Draws) != 0 || stopped.Stopped == nil || stopped.Stopped.Code != "BINGO_COMPLETE" {
		t.Fatalf("stop %+v", stopped)
	}
	claimed, err := action("claim-board", "board", 0)
	if err != nil {
		t.Fatal(err)
	}
	if claimed.Bingo.Round != 3 || claimed.Bingo.Marked != 0 || claimed.Bingo.Points != 24 || len(claimed.Prizes) != 1 ||
		inventoryRow(t, db, id, 3, 5001).quantity != 1 {
		t.Fatalf("claim %+v", claimed)
	}
	after := draw("next-card", 900, 1)
	if after.Bingo.Points != 25 || after.Bingo.Marked != 1 {
		t.Fatalf("next %+v", after)
	}
	// Old answers remain replayable after a reset; neither the old final draw
	// nor the old claim may reset or re-award the current card.
	if replay := draw("last-ten", 900, 10); !reflect.DeepEqual(replay, full) {
		t.Fatal("draw replay changed")
	}
	if replay, err := action("claim-board", "board", 0); err != nil || !reflect.DeepEqual(replay, claimed) {
		t.Fatalf("claim replay %+v %v", replay, err)
	}
	if !reflect.DeepEqual(state(), after.Bingo) {
		t.Fatal("replay changed live card")
	}
	_, err = action("claim-board", "mileage", 0)
	expectCode(t, err, "REQUEST_ID_CONFLICT")
}

func TestBingoMileageAndLegacyBox(t *testing.T) {
	db := datatest.MySQL(t)
	st, data, ctx := newGrantlessStore(db), bingoData(t, 3), context.Background()
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	giveItems(t, db, id, map[[2]int]int{{24, 900}: 20, {24, 901}: 20})
	row, _ := data.Lottery(900)
	draw, err := st.Gacha(ctx, store.GachaDraw{AccountID: id, RequestID: "mileage-ten", Count: 10, Data: data, Lottery: row, Rand: firstBingoChoice{}, Now: 1000})
	if err != nil {
		t.Fatal(err)
	}
	if len(draw.Draws) != 3 || draw.Bingo.Points != 3 || draw.Stopped == nil || draw.Stopped.Code != "BINGO_MILEAGE_READY" || draw.Holdings["24:900"] != 17 {
		t.Fatalf("mileage stop %+v", draw)
	}
	_, err = st.OpenBox(ctx, data, id, 900, "box-blocked", 1000, func(int) int { return 0 })
	expectCode(t, err, "BINGO_MILEAGE_READY")
	claimed, err := st.BingoChange(ctx, store.BingoAction{AccountID: id, RequestID: "claim-mileage", Mode: "mileage", Data: data, Rand: firstBingoChoice{}, Now: 1000})
	if err != nil {
		t.Fatal(err)
	}
	if claimed.Bingo.Points != 0 || claimed.Bingo.Marked != 0 || claimed.Bingo.Round != 2 || len(claimed.Prizes) != 1 {
		t.Fatalf("mileage claim %+v", claimed)
	}
	opened, err := st.OpenBox(ctx, data, id, 900, "legacy-box", 1000, func(int) int { return 0 })
	if err != nil {
		t.Fatal(err)
	}
	if opened.Bingo == nil || opened.Bingo.Points != 1 || opened.Bingo.Marked != 1 || opened.Left != 16 {
		t.Fatalf("legacy box %+v", opened)
	}
	replay, err := st.OpenBox(ctx, data, id, 900, "legacy-box", 1000, func(int) int { t.Fatal("box replay rolled"); return 0 })
	openedJSON, _ := json.Marshal(opened)
	replayJSON, _ := json.Marshal(replay)
	if err != nil || string(replayJSON) != string(openedJSON) {
		t.Fatalf("box replay %+v %v", replay, err)
	}
	state, err := st.BingoState(ctx, id, data, firstBingoChoice{}, 1000)
	if err != nil || !reflect.DeepEqual(state, opened.Bingo) {
		t.Fatalf("legacy persisted %+v %v", state, err)
	}
	// A second completion of the same permanent gift grants replacement coins.
	_, err = st.Gacha(ctx, store.GachaDraw{AccountID: id, RequestID: "mileage-again", Count: 10, Data: data, Lottery: row, Rand: firstBingoChoice{}, Now: 1000})
	if err != nil {
		t.Fatal(err)
	}
	claimed, err = st.BingoChange(ctx, store.BingoAction{AccountID: id, RequestID: "claim-again", Mode: "mileage", Data: data, Rand: firstBingoChoice{}, Now: 1000})
	if err != nil {
		t.Fatal(err)
	}
	if claimed.Prizes[0].Stocks[0] != 4 || claimed.Wallet.Koin != 5 || claimed.Bingo.Points != 0 {
		t.Fatalf("replacement %+v", claimed)
	}
}

func TestBingoConcurrentRetryAndDailyAllowance(t *testing.T) {
	db := datatest.MySQL(t)
	st, data, ctx := newGrantlessStore(db), bingoData(t, 100), context.Background()
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	giveItems(t, db, id, map[[2]int]int{{24, 900}: 20, {24, 901}: 20})
	row, _ := data.Lottery(900)
	const workers = 6
	results, errs := make([]store.DrawResult, workers), make([]error, workers)
	var wg sync.WaitGroup
	for i := range workers {
		wg.Add(1)
		go func() {
			defer wg.Done()
			results[i], errs[i] = st.Gacha(ctx, store.GachaDraw{AccountID: id, RequestID: "same-draw", Count: 10, Data: data, Lottery: row, Rand: firstBingoChoice{}, Now: 1000})
		}()
	}
	wg.Wait()
	for i := range workers {
		if errs[i] != nil {
			t.Fatal(errs[i])
		}
		if !reflect.DeepEqual(results[i], results[0]) {
			t.Fatalf("retry %d differs", i)
		}
	}
	if results[0].Bingo.Points != 10 || inventoryRow(t, db, id, 24, 900).quantity != 10 || inventoryRow(t, db, id, 34, 5006).quantity != 6 {
		t.Fatalf("concurrent %+v", results[0])
	}
	giveItems(t, db, id, map[[2]int]int{{24, 900}: 15, {24, 901}: 15})
	for i, count := range []int{10, 5} {
		if _, err := st.Gacha(ctx, store.GachaDraw{AccountID: id, RequestID: fmt.Sprintf("finish-%d", i), Count: count,
			Data: data, Lottery: row, Rand: firstBingoChoice{}, Now: 1000}); err != nil {
			t.Fatal(err)
		}
	}
	for i := range workers {
		wg.Add(1)
		go func() {
			defer wg.Done()
			results[i], errs[i] = st.BingoChange(ctx, store.BingoAction{AccountID: id, RequestID: "same-claim",
				Mode: "board", Data: data, Rand: firstBingoChoice{}, Now: 1000})
		}()
	}
	wg.Wait()
	for i := range workers {
		if errs[i] != nil || !reflect.DeepEqual(results[i], results[0]) {
			t.Fatalf("claim retry %d differs: %+v %v", i, results[i], errs[i])
		}
	}
	if results[0].Bingo.Round != 2 || results[0].Bingo.Points != 25 || len(results[0].Prizes) != 1 ||
		inventoryRow(t, db, id, 3, 5001).quantity != 1 {
		t.Fatalf("concurrent claim %+v", results[0])
	}
	items := []lottery.StockItem{{Category: 24, ItemID: 902, Count: 5}, {Category: 24, ItemID: 901, Count: 5}}
	_, err := st.ClaimLotteryDaily(ctx, store.DailyClaim{AccountID: id, Activity: lottery.ActivityGacha, Day: "2026-10-16", Items: items, Data: data, Now: 1000})
	if err != nil {
		t.Fatal(err)
	}
	_, err = st.ClaimLotteryDaily(ctx, store.DailyClaim{AccountID: id, Activity: lottery.ActivityBingo, Day: "2026-10-16", Items: items, Data: data, Now: 1000})
	expectCode(t, err, "ALREADY_CLAIMED")
	if inventoryRow(t, db, id, 24, 902).quantity != 5 {
		t.Fatal("daily granted twice")
	}
}

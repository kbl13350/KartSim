package store_test

import (
	"context"
	"fmt"
	"testing"
	"time"

	"kartsim/internal/data/datatest"
	"kartsim/internal/data/lottery"
	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
)

func seasonID(n int) string { return fmt.Sprintf("22220000-0000-4000-8000-%012d", n) }
func TestSeasonExchangeAndQuests(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	at := time.Date(2026, 12, 20, 10, 0, 0, 0, time.UTC).UnixMilli()
	giveItems(t, db, id, map[[2]int]int{{34, 895}: 120, {56, 3}: 150})
	act := store.SeasonAction{RequestID: seasonID(1), Action: "mix", Key: "mix.4449"}
	for range 2 {
		result, err := st.SeasonAction(ctx, id, at, act)
		if err != nil || len(result.Stocks) != 1 || result.Stocks[0] != 32832 {
			t.Fatal(result, err)
		}
	}
	act.RequestID = seasonID(2)
	_, err := st.SeasonAction(ctx, id, at, act)
	expectCode(t, err, "SEASON_LIMIT")
	if inventoryRow(t, db, id, 34, 895).quantity != 70 {
		t.Fatal("duplicate charge")
	}
	for i := range 6 {
		act = store.SeasonAction{RequestID: seasonID(10 + i), Action: "exchange", Key: "exchange.3.14.29079"}
		_, err = st.SeasonAction(ctx, id, at, act)
		if i == 5 {
			expectCode(t, err, "SEASON_LIMIT")
		} else if err != nil {
			t.Fatal(err)
		}
	}
	if _, err = st.SeasonAction(ctx, id, at+4*season.Day, act); err != nil {
		t.Fatal("weekly reset", err)
	}
	if inventoryRow(t, db, id, 56, 3).quantity != 30 {
		t.Fatal("exchange cost")
	}
	elapsed := 45000
	for i := range 6 {
		track := "panda_R02"
		uses := 0
		if i == 0 {
			track = "panda_I01"
			uses = 10
		}
		for range 2 {
			dupe, _, err := st.SaveSettlement(ctx, store.Settlement{RaceID: id + fmt.Sprint(i), Snapshot: "{}", RoomID: "season", TrackID: track, Item: true, SeasonVerified: true, CreatedAt: at + int64(i)*50000,
				Results: []store.SettledResult{{PlayerID: "p", AccountID: id, Name: "p", Kart: 1645, WaterUses: uses, Rank: 1, ElapsedMs: &elapsed}}})
			if err != nil {
				t.Fatal(dupe, err)
			}
		}
	}
	view, err := st.SeasonView(ctx, id, at+600000)
	if err != nil || view.Tasks[2188] != 5 || view.Tasks[2189] != 10 || view.Tasks[2190] != 5 {
		t.Fatal(view.Tasks, err)
	}
	next, err := st.SeasonView(ctx, id, at+season.Day)
	if err != nil || next.Tasks[2188] != 5 || next.Tasks[2189] != 0 {
		t.Fatal(next.Tasks, err)
	}
	box, err := st.RewardBox(ctx, id, at+600000)
	if err != nil {
		t.Fatal(err)
	}
	count := 0
	for _, row := range box {
		if row.Category == 34 && row.ItemID == 895 {
			count += row.Count
		}
	}
	if count != 5 {
		t.Fatal("expected one five-core grant", count)
	}
}
func TestPassAndAttendance(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	at := season.Data.Pass.From
	giveItems(t, db, id, map[[2]int]int{{23, 97}: 1, {23, 99}: 1, {23, 96}: 590})
	command := func(i int, now int64, action, key string, n int) (store.SeasonResult, error) {
		return st.SeasonAction(ctx, id, now, store.SeasonAction{RequestID: seasonID(i), Action: action, Key: key, Index: n})
	}
	_, err := command(1, at-1, "pass", "normal", 1)
	expectCode(t, err, "SEASON_CLOSED")
	if _, err := command(1, at, "pass", "normal", 1); err != nil {
		t.Fatal(err)
	}
	_, err = command(2, at, "pass", "normal", 1)
	expectCode(t, err, "SEASON_CLAIMED")
	_, err = command(3, at, "pass", "premium", 1)
	expectCode(t, err, "SEASON_LOCKED")
	if _, err = command(4, at, "activate", "premium", 0); err != nil {
		t.Fatal(err)
	}
	if _, err = command(5, at, "pass", "premium", 1); err != nil {
		t.Fatal(err)
	}
	_, err = command(6, at, "activate", "special", 0)
	expectCode(t, err, "SEASON_LOCKED")
	if r, err := command(7, at, "attend", "", 0); err != nil || len(r.Stocks) != 1 {
		t.Fatal(r, err)
	}
	elapsed := 80000
	for i := range 13 {
		if i == 3 {
			if _, err = command(10, at+290000, "level", "normal", 590); err != nil {
				t.Fatal(err)
			}
			if _, err = command(11, at+290000, "activate", "special", 0); err != nil {
				t.Fatal(err)
			}
		}
		_, _, err := st.SaveSettlement(ctx, store.Settlement{RaceID: id + fmt.Sprint(i), Snapshot: "{}", RoomID: "season", SeasonVerified: true, CreatedAt: at + int64(i)*100000,
			Results: []store.SettledResult{{PlayerID: "p", AccountID: id, Name: "p", DistanceMeters: 3100, Rank: 1, ElapsedMs: &elapsed}}})
		if err != nil {
			t.Fatal(err)
		}
	}
	view, err := st.SeasonView(ctx, id, at+1300000)
	if err != nil || view.State.PassPoints != 660 || view.State.SpecialPoints != 60 {
		t.Fatal(view.State, err)
	}
	if r, err := command(12, at+season.Day, "attend", "", 0); err != nil || len(r.Stocks) != 2 {
		t.Fatal(r, err)
	}
	_, err = command(13, at+season.Day, "attend", "", 0)
	expectCode(t, err, "SEASON_CLAIMED")
	if _, err = command(14, at+season.Day, "pass", "special", 3); err != nil {
		t.Fatal(err)
	}
	_, err = command(15, at+season.Day, "pass", "special", 4)
	expectCode(t, err, "SEASON_LOCKED")
	for range 2 {
		if r, err := command(16, at+season.Day, "passAll", "", 0); err != nil || len(r.Stocks) != 60 {
			t.Fatal(len(r.Stocks), err)
		}
	}
	_, err = command(17, at+season.Day, "passAll", "", 0)
	expectCode(t, err, "SEASON_CLAIMED")
}
func TestOnlineJackpotAndPixel(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	at := time.Date(2026, 12, 25, 12, 0, 0, 0, time.UTC).UnixMilli()
	for i := range 46 {
		if _, err := st.SeasonPulse(ctx, id, at+int64(i)*60000); err != nil {
			t.Fatal(err)
		}
	}
	now := at + 45*60000
	if _, err := st.SeasonAction(ctx, id, now, store.SeasonAction{RequestID: seasonID(1), Action: "online", Index: 53}); err != nil {
		t.Fatal(err)
	}
	_, err := st.SeasonAction(ctx, id, now, store.SeasonAction{RequestID: seasonID(2), Action: "online", Index: 53})
	expectCode(t, err, "SEASON_LOCKED")
	j := season.Data.Jackpot
	_, end := j.Bounds(now)
	datatest.Exec(t, db, "DELETE FROM season_draws WHERE event_id=? AND draw_at=?", j.ID, end)
	t.Cleanup(func() { db.Exec("DELETE FROM season_draws WHERE event_id=? AND draw_at<=?", j.ID, end) })
	for range 2 {
		if err := st.FinishJackpots(ctx, end); err != nil {
			t.Fatal(err)
		}
	}
	entries, err := st.RewardBox(ctx, id, end)
	if err != nil || len(entries) != 3 {
		t.Fatal(entries, err)
	}
	d, _ := lottery.Default()
	for _, entry := range entries {
		if _, err := st.ClaimRewardBox(ctx, d, id, []int64{entry.ID}, end); err != nil {
			t.Fatal(err)
		}
	}
	if inventoryRow(t, db, id, 34, 895).quantity != 3 || inventoryRow(t, db, id, 24, 1255).quantity != 30 {
		t.Fatal("incorrect jackpot")
	}
	giveItems(t, db, id, map[[2]int]int{{34, 482}: 1})
	r, err := st.SeasonAction(ctx, id, end, store.SeasonAction{RequestID: seasonID(5), Action: "pixelStart", Index: 2})
	if err != nil || r.Round == nil {
		t.Fatal(r, err)
	}
	moves := []store.PixelMove{{At: 200, Column: 4}, {At: 220, Column: 2}}
	finish := store.SeasonAction{RequestID: seasonID(6), Action: "pixelEnd", Key: r.Round.Key, Moves: moves}
	_, err = st.SeasonAction(ctx, id, end, finish)
	expectCode(t, err, "SEASON_LOCKED")
	_, err = st.SeasonAction(ctx, id, r.Round.End, finish)
	expectCode(t, err, "INVALID_SEASON_ACTION")
	finish.Moves = moves[:1]
	if _, err = st.SeasonAction(ctx, id, r.Round.End, finish); err != nil {
		t.Fatal(err)
	}
}

func TestSeasonReturnAndPromise(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	ids, _ := messengerAccounts(t, db, 3)
	now := time.Date(2026, 12, 20, 1, 0, 0, 0, time.UTC).UnixMilli()
	for i, id := range ids {
		seen := now - 31*season.Day
		if i == 1 {
			seen++
		}
		datatest.Exec(t, db, "UPDATE accounts SET created_at=?,last_seen_at=? WHERE id=?", seen-season.Day, seen, id)
		if i == 2 {
			if err := st.CreateSession(ctx, "d0ab-"+id, id, now+10000, store.LoginRecord{At: now}); err != nil {
				t.Fatal(err)
			}
		} else if _, err := st.SeenActivity(ctx, id, store.LoginRecord{At: now}, season.DayStart(now, 0)); err != nil {
			t.Fatal(err)
		}
		for range 2 {
			if _, err := st.SeasonPulse(ctx, id, now); err != nil {
				t.Fatal(err)
			}
		}
		v, err := st.SeasonView(ctx, id, now)
		if err != nil || (v.State.ReturnAt == now) != (i != 1) || (v.State.ReturnDays == 1) != (i != 1) {
			t.Fatal(i, v.State, err)
		}
		_, err = st.SeasonAction(ctx, id, now, store.SeasonAction{Action: "promise", Index: 5, RequestID: seasonID(50)})
		if i == 1 {
			expectCode(t, err, "SEASON_LOCKED")
			continue
		}
		if err != nil {
			t.Fatal(err)
		}
		_, err = st.SeasonAction(ctx, id, now, store.SeasonAction{Action: "promise", Index: 15, RequestID: seasonID(51)})
		expectCode(t, err, "SEASON_CLAIMED")
		for d := range 5 {
			day := now + int64(d)*season.Day
			if _, err := st.SeasonPulse(ctx, id, day); err != nil {
				t.Fatal(err)
			}
			if _, err := st.SeasonAction(ctx, id, day, store.SeasonAction{Action: "checkin", RequestID: seasonID(60 + d)}); err != nil {
				t.Fatal(err)
			}
			_, err = st.SeasonAction(ctx, id, day, store.SeasonAction{Action: "checkin", RequestID: seasonID(70 + d)})
			expectCode(t, err, "SEASON_CLAIMED")
		}
		_, err = st.SeasonAction(ctx, id, now+8*season.Day, store.SeasonAction{Action: "checkin", RequestID: seasonID(99)})
		expectCode(t, err, "SEASON_CLOSED")
	}
}
func TestSeasonWishesAndDefaultPromise(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	giveItems(t, db, id, map[[2]int]int{{34, 864}: 4})
	now := time.Date(2026, 12, 20, 1, 0, 0, 0, time.UTC).UnixMilli()
	key := fmt.Sprint(season.DayStart(now, 6))
	// Pre-deal two multiple-choice wishes and one free redraw. The following day
	// is drawn by the real selection algorithm.
	datatest.Exec(t, db, `INSERT INTO season_accounts(account_id,season_id,state_json,updated_at) VALUES(?,?,?,?)`, id, season.Data.Pass.ID, fmt.Sprintf(`{"returnAt":%d,"returnDays":1,"wishes":{"day":%s,"cards":[{"id":24},{"id":25},{"id":13}]}}`, now, key), now)
	for range 2 {
		if _, err := st.SeasonPulse(ctx, id, now); err != nil {
			t.Fatal(err)
		}
	}
	apply := func(n int, action string, index, price, stock int, at int64) error {
		_, err := st.SeasonAction(ctx, id, at, store.SeasonAction{RequestID: seasonID(n), Action: action, Index: index, Key: key, Stock: stock, Price: price})
		return err
	}
	for range 2 {
		if err := apply(101, "wishChange", 24, 0, 0, now); err != nil {
			t.Fatal(err)
		}
	}
	expectCode(t, apply(102, "wishComplete", 25, 0, 0, now), "PRICE_CHANGED")
	if err := apply(103, "wishComplete", 25, 1, 0, now); err != nil {
		t.Fatal(err)
	}
	if err := apply(104, "wishComplete", 13, 1, 0, now); err != nil {
		t.Fatal(err)
	}
	if inventoryRow(t, db, id, 34, 864).quantity != 2 {
		t.Fatal("wish price")
	}
	if err := apply(105, "wishClaim", 25, 0, 29095, now); err == nil {
		t.Fatal("accepted another wish's prize")
	}
	if err := apply(106, "wishClaim", 25, 0, 12458, now); err != nil {
		t.Fatal(err)
	}
	expectCode(t, apply(107, "wishClaim", 25, 0, 12458, now), "SEASON_LOCKED")
	view, err := st.SeasonView(ctx, id, now)
	w := view.State.Wishes
	if err != nil || w.Cards[0].ID == 24 || w.Total != 2 || w.Changed != 3 || w.Cards[1].Stock != 12458 || w.Cards[2].Stock != 0 {
		t.Fatal(err, w)
	}
	if _, err = st.SeasonPulse(ctx, id, now+season.Day); err != nil {
		t.Fatal(err)
	}
	expectCode(t, apply(108, "wishClaim", 13, 0, 29095, now+season.Day), "SEASON_LOCKED")
	view, err = st.SeasonView(ctx, id, now+season.Day)
	w = view.State.Wishes
	if err != nil || w.Changed != 0 || len(w.Cards) != 3 || view.State.ReturnDays != 2 || view.State.PromiseDays != 10 || view.State.PromiseTarget != "return" {
		t.Fatal(view.State, err)
	}
	var count int
	for _, sid := range []int{30002, 27879, 12458, 29097} {
		count += len(season.Data.Rewards[sid].Items)
	}
	box, err := st.RewardBox(ctx, id, now+season.Day)
	if err != nil || len(box) != count {
		t.Fatal(err, box, count)
	}
}
func TestPixelReplayVector(t *testing.T) {
	round := store.PixelRound{Level: 3, Seed: 4294967294}
	var moves []store.PixelMove
	for i, column := range []int{2, 5, 5, 3, 5, 8, 3} {
		moves = append(moves, store.PixelMove{At: i*1600 + 500, Column: column})
	}
	if score, err := store.PixelScore(round, moves); score != 1200 || err != nil {
		t.Fatal(score, err)
	}
}

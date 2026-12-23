package store_test

import (
	"context"
	"testing"
	"time"

	"kartsim/internal/data/datatest"
	"kartsim/internal/data/store"
)

func TestCoupleAcceptInventoryAndRaceBonus(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	ids, _ := messengerAccounts(t, db, 3)
	now := time.Date(2026, 12, 25, 7, 0, 0, 0, time.UTC).UnixMilli()
	if st.CoupleLetter(ctx, ids[0], ids[1], false, now) == nil {
		t.Fatal("letter required")
	}
	giveItems(t, db, ids[0], map[[2]int]int{{23, 4}: 2})
	if err := st.CoupleLetter(ctx, ids[0], ids[1], false, now); err != nil {
		t.Fatal(err)
	}
	if inventoryOf(t, st, ids[0], now)[[2]int{23, 4}].Quantity != 2 {
		t.Fatal("charged before acceptance")
	}
	ch := make(chan error, 2)
	for _, id := range ids[1:] {
		go func() { ch <- st.CoupleLetter(ctx, ids[0], id, true, now) }()
	}
	a, b := <-ch, <-ch
	if (a == nil) == (b == nil) {
		t.Fatal(a, b)
	}
	p, err := st.Partner(ctx, ids[0])
	if err != nil || p == nil || p.Since != now {
		t.Fatal(p, err)
	}
	if inventoryOf(t, st, ids[0], now)[[2]int{23, 4}].Quantity != 1 {
		t.Fatal("letter charged twice")
	}
	for _, id := range []string{ids[0], p.ID} {
		if inventoryOf(t, st, id, now)[[2]int{23, 5}].Quantity != 1 {
			t.Fatal("missing ring", id)
		}
	}
	elapsed := 60000
	settle := func(suffix string, at int64, expect int64) {
		in := store.Settlement{RaceID: ids[0] + suffix, RoomID: "room", Gameplay: "ordinary", TrackID: "village_R01", Snapshot: "{}", CreatedAt: at, RewardDay: "20261225"}
		for i, id := range ids {
			in.Results = append(in.Results, store.SettledResult{AccountID: id, PlayerID: id, Name: "player", Rank: i + 1, ElapsedMs: &elapsed})
			in.Rewards = append(in.Rewards, store.SettledReward{AccountID: id, Exp: 100, Lucci: 110, BonusLucci: 10})
		}
		dup, rows, err := st.SaveSettlement(ctx, in)
		if dup || err != nil || len(rows) != 3 {
			t.Fatal(dup, err, rows)
		}
		for _, r := range rows {
			want := int64(100)
			if r.AccountID == ids[0] || r.AccountID == p.ID {
				want = expect
			}
			if r.Exp != want || r.Lucci != want+10 {
				t.Fatalf("wanted %d, got %+v", want, r)
			}
		}
		if dup, rows, err := st.SaveSettlement(ctx, in); err != nil || !dup || len(rows) != 0 {
			t.Fatal(dup, rows, err)
		}
	}
	settle("a", now-1, 100)
	settle("b", now+1, 122)
	if st.BreakCouple(ctx, ids[0], p.ID, p.Since-1, now+2) == nil {
		t.Fatal("stale confirmation")
	}
	if err := st.BreakCouple(ctx, ids[0], p.ID, p.Since, now+2); err != nil {
		t.Fatal(err)
	}
	for _, id := range ids {
		if p, err := st.Partner(ctx, id); err != nil || p != nil {
			t.Fatal(p, err)
		}
		if inventoryOf(t, st, id, now+2)[[2]int{23, 5}].Quantity != 0 {
			t.Fatal("orphan ring", id)
		}
	}
	settle("c", now+3, 100)
	if _, err := st.AddBlock(ctx, p.ID, ids[0], now+3); err != nil {
		t.Fatal(err)
	}
	if st.CoupleLetter(ctx, ids[0], p.ID, true, now+4) == nil {
		t.Fatal("block ignored")
	}
}

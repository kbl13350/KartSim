package store_test

import (
	"context"
	"fmt"
	"sync"
	"testing"

	"kartsim/internal/data/datatest"
	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
	"kartsim/internal/shared/competition"
)

func TestTierSeasonResultsAndClaims(t *testing.T) {
	db := datatest.MySQL(t)
	ctx := context.Background()
	ids, names := messengerAccounts(t, db, 8)
	st := newGrantlessStore(db)
	cfg := competition.TierByID(82)
	t0 := cfg.From
	uid := ids[0]
	box := func(at int64) int {
		items, err := st.RewardBox(ctx, uid, at)
		if err != nil {
			t.Fatal(err)
		}
		n := 0
		for _, e := range items {
			if e.Source == "tier" {
				n++
			}
		}
		return n
	}
	view := func(at int64) store.TierBoard {
		v, e := st.TierView(ctx, uid, 82, at)
		if e != nil {
			t.Fatal(e)
		}
		return v
	}
	start := view(t0)
	if start.Score.MP != 1499 || start.Score.Peak != 0 || !start.Open || start.Eligible {
		t.Fatal(start)
	}
	_, err := st.TierClaim(ctx, uid, 82, t0)
	expectCode(t, err, "SEASON_LOCKED")
	run := func(i int) store.Settlement {
		at := t0 + int64(i)*100_000
		in := store.Settlement{SeasonVerified: true, RaceID: fmt.Sprintf("%s-%d", uid, i), RoomID: "tier", TierSeason: 82, TierAt: at, CreatedAt: at + 60_000, ReceivedAt: at + 60_100, Tier: true,
			Gameplay: cfg.Mode, TrackID: cfg.Game().Levels[0][0], Snapshot: "{}"}
		for k := range ids {
			elapsed := 50_000 + 100*k
			row := store.SettledResult{Kart: 1, Name: names[k], PlayerID: ids[k], AccountID: ids[k], ElapsedMs: &elapsed, Rank: k + 1}
			if k == 7 {
				row.ElapsedMs = nil
			}
			in.Results = append(in.Results, row)
		}
		return in
	}
	for i := range 5 {
		in := run(i)
		for repeat := range 2 {
			dupe, _, err := st.SaveSettlement(ctx, in)
			if err != nil || dupe != (repeat == 1) {
				t.Fatal(i, repeat, err)
			}
		}
		if i == 3 && view(in.ReceivedAt).Score.Peak > 0 {
			t.Fatal("early grade")
		}
	}
	after := view(t0 + 600_000)
	if after.Score.Games != 5 || after.Score.MP <= 1499 || after.Score.Peak != after.Score.MP || after.Score.Wins != 5 || after.Score.Rank < 1 || after.Eligible ||
		after.Total < 7 || len(after.Rows) < 7 || after.Rows[0].Kart != 1 || box(t0+600_000) == 0 {
		t.Fatal(after)
	}
	if score, e := st.TierRating(ctx, uid, 82); e != nil || score != after.Score.MP {
		t.Fatal(score, e)
	}
	if last, e := st.TierView(ctx, ids[7], 82, t0+600_000); e != nil || last.Score.MP >= 1499 || last.Score.Rank > 0 {
		t.Fatal(last, e)
	}
	_, err = st.TierClaim(ctx, uid, 82, cfg.Reward.From-1)
	expectCode(t, err, "SEASON_CLOSED")
	at := cfg.Reward.From
	if !view(at).Eligible || view(cfg.Reward.Until).Eligible {
		t.Fatal("incorrect claim window")
	}
	count := box(at)
	var wg sync.WaitGroup
	for range 8 {
		wg.Go(func() {
			rec, e := st.TierClaim(ctx, uid, 82, at)
			if e != nil || rec.Rank != after.Score.Rank || len(rec.Stocks) != 2 {
				t.Errorf("claim: %+v %v", rec, e)
			}
		})
	}
	wg.Wait()
	expected := 0
	for _, id := range season.Tier.Prizes[82].SeasonReward(after.Score.Peak, after.Score.Rank) {
		expected += len(season.Tier.Rewards[id].Items)
	}
	if view(at).Eligible || !view(at).Score.Claimed || box(at)-count != expected {
		t.Fatalf("claims %d want %d", box(at)-count, expected)
	}
	for i := 5; i < 10; i++ {
		invalid := run(i)
		switch i {
		case 5:
			invalid.SeasonVerified = false
		case 6:
			invalid.Results = invalid.Results[:7]
		case 7:
			invalid.ReceivedAt = at
		case 8:
			invalid.Results[4].Kart = 795
		case 9:
			invalid.TierAt = t0 - 1
		}
		if _, _, err := st.SaveSettlement(ctx, invalid); err != nil {
			t.Fatal(err)
		}
	}
	if view(at).Score.Games != 5 {
		t.Fatal("invalid result changed board")
	}
}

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
	"kartsim/internal/shared/competition"
)

func TestRotationRewardsAreDailyAndClaimedOnce(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ids, _ := messengerAccounts(t, db, 1)
	ctx := context.Background()
	id := ids[0]
	now := time.Date(2027, 1, 3, 23, 59, 59, 0, season.Beijing).UnixMilli()
	elapsed := 64430
	racer := store.SettledResult{Rank: 1, Team: 3, PlayerID: "a", AccountID: id, Name: "a", DistanceMeters: 1300, ElapsedMs: &elapsed}
	in := store.Settlement{CreatedAt: now, SeasonVerified: true, Rotation: true, Team: true, Gameplay: competition.DuoSpeed,
		WinningTeam: 3, RoomID: "rotRoom", TrackID: "village_R01", Snapshot: "{}", Results: []store.SettledResult{racer}}
	submit := func(i int, duplicate bool) {
		t.Helper()
		in.RaceID = "rot-" + id + "-" + fmt.Sprint(i)
		if dup, _, err := st.SaveSettlement(ctx, in); err != nil || duplicate != dup {
			t.Fatal(i, err, dup)
		}
	}
	boxes := func(n int, source string) []int64 {
		t.Helper()
		entries, err := st.RewardBox(ctx, id, in.CreatedAt)
		if err != nil {
			t.Fatal(err)
		}
		var ids []int64
		for _, e := range entries {
			if e.Source == source {
				ids = append(ids, e.ID)
			}
		}
		if len(ids) != n {
			t.Fatal(n, entries)
		}
		return ids
	}
	in.Results[0].Left = true
	submit(1, false)
	in.Results[0].Left = false
	in.Results[0].ElapsedMs = nil
	in.Results[0].DistanceMeters = 40
	submit(2, false)
	boxes(0, "rotation")
	in.Results[0] = racer
	submit(3, false)
	submit(3, true)
	boxes(2, "rotation")
	submit(4, false)
	submit(5, false)
	submit(6, false)
	v, err := st.SeasonView(ctx, id, now)
	if err != nil || v.Tasks[2204] != 3 {
		t.Fatal(err, v.Tasks)
	}
	rewards := boxes(5, "rotation")
	before, _, _ := st.AccountSummary(ctx, id, now)
	data, _ := lottery.Default()
	if _, err := st.ClaimRewardBox(ctx, data, id, rewards, now); err != nil {
		t.Fatal(err)
	}
	if _, err := st.ClaimRewardBox(ctx, data, id, rewards, now); err == nil {
		t.Fatal("duplicate claim")
	}
	after, _, err := st.AccountSummary(ctx, id, now)
	if err != nil || after.Exp-before.Exp != 25000 {
		t.Fatal(err, after.Exp, before.Exp)
	}
	in.CreatedAt = now + 1000
	in.Gameplay = competition.MiniBoost
	in.Team = false
	submit(7, false)
	boxes(2, "rotation")
	in.CreatedAt = now + 7*season.Day
	in.Gameplay = competition.DuoSpeed
	in.Team = true
	submit(8, false)
	v, err = st.SeasonView(ctx, id, in.CreatedAt)
	if err != nil || v.State.Progress[fmt.Sprintf("rotation.%d.3.0", season.DayStart(in.CreatedAt, 0))] != 1 {
		t.Fatal(err)
	}
	boxes(4, "rotation")
}

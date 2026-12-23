package store_test

import (
	"context"
	"kartsim/internal/data/datatest"
	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
	"kartsim/internal/data/timeattack"
	"sync"
	"testing"
)

func TestCompetitiveAdmissionRankingAndAwards(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	ids, names := messengerAccounts(t, db, 3)
	id := ids[0]
	c := season.Contest(509, 0)
	at := c.From + 60000
	first := c.Weeks[0].Slots[0].Track
	giveItems(t, db, id, map[[2]int]int{{3, 1644}: 1, {34, 747}: 1})
	entry := store.ContestEntry{Season: 509, Week: 1, RequestID: seasonID(1), Track: first, Kart: 1644}
	enter := func(in store.ContestEntry, now int64) error { return st.EnterContest(ctx, id, in, now) }
	expectCode(t, enter(entry, c.From-1), "SEASON_CLOSED")
	expectCode(t, enter(entry, at), "COMPETITIVE_KART")
	if err := st.SaveAccountProfile(ctx, id, `{"equipment":{"itemIds":{"3":1644}}}`, at); err != nil {
		t.Fatal(err)
	}
	view := func(now int64) store.ContestBoard {
		b, err := st.ContestView(ctx, id, 509, 1, now)
		if err != nil {
			t.Fatal(err)
		}
		return b
	}
	if b := view(at); !b.Open || b.Week != 1 || b.Tickets != 1 {
		t.Fatal(b)
	}
	var wg sync.WaitGroup
	for range 4 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if e := enter(entry, at); e != nil {
				t.Error(e)
			}
		}()
	}
	wg.Wait()
	if view(at).Used[first] != 1 {
		t.Fatal("entry was not idempotent")
	}
	swapped := entry
	swapped.Track = c.Weeks[0].Slots[1].Track
	expectCode(t, enter(swapped, at), "REQUEST_ID_CONFLICT")
	if e := enter(entry, at); e != nil {
		t.Fatal(e)
	}
	var expected int
	for i, slot := range c.Weeks[0].Slots {
		entry.RequestID = seasonID(i + 1)
		entry.Track = slot.Track
		if e := enter(entry, at); e != nil {
			t.Fatal(e)
		}
		ms := season.Competitive.Tracks[entry.Track].Time
		run := store.TimeAttackRun{TrackID: entry.Track, AccountID: id, RequestID: entry.RequestID, Mode: timeattack.ModeCompetitive, Speed: 7, Kart: store.TimeAttackKart{ItemID: 1644},
			ElapsedMs: ms, Now: at, Day: "2026-12-24", BoosterCount: 25, Replay: []byte{1}}
		_, err := st.SettleTimeAttack(ctx, run)
		if err == nil {
			t.Fatal("instant finish")
		}
		at += ms + 10000
		run.Now = at
		r, err := st.SettleTimeAttack(ctx, run)
		if err != nil {
			t.Fatal(err)
		}
		if r.Contest == nil || !r.ModeNewRecord || r.Contest.Grade != 3 || r.Contest.Record != 10000 || r.Contest.Crash != 300 {
			t.Fatalf("%+v", r)
		}
		expected += r.Contest.Points
		if i == 2 {
			expected += c.Bonus
		}
		again, err := st.SettleTimeAttack(ctx, run)
		if err != nil || again.Contest.Weekly != expected {
			t.Fatalf("receipt %+v %v", again.Contest, err)
		}
		b := view(at)
		if i < 2 && (b.Positions[0].Points != 0 || b.Positions[1].Points != 0) {
			t.Fatal("incomplete week counted")
		}
		if i == 2 && (b.Positions[0].Points != expected || b.Positions[1].Points != expected || r.Contest.Total != expected || b.Positions[1].Rank < 1) {
			t.Fatal("missing completed week", b)
		}
	}
	// Reports are idempotent and require a ranked rider other than oneself.
	expectCode(t, st.ContestReport(ctx, id, 509, 1, names[0], at), "INVALID_SEASON_ACTION")
	expectCode(t, st.ContestReport(ctx, id, 509, 1, names[2], at), "INVALID_SEASON_ACTION")
	if _, err := st.ContestRiderRecord(ctx, 509, 1, names[2], at); err == nil {
		t.Fatal("unranked record visible")
	}
	if r, err := st.ContestRiderRecord(ctx, 509, 1, names[0], at); err != nil || r.Positions[1].Points != expected {
		t.Fatalf("ranked record missing %+v %v", r, err)
	}
	for range 2 {
		if err := st.ContestReport(ctx, ids[1], 509, 1, names[0], at); err != nil {
			t.Fatal(err)
		}
	}
	entry.Track = first
	for i := range 9 {
		entry.RequestID = seasonID(4 + i)
		if e := enter(entry, at); e != nil {
			t.Fatal(e)
		}
	}
	entry.RequestID = seasonID(14)
	expectCode(t, enter(entry, at), "PRICE_CHANGED")
	entry.Ticket = true
	for range 2 {
		if e := enter(entry, at); e != nil {
			t.Fatal(e)
		}
	}
	entry.RequestID = seasonID(15)
	expectCode(t, enter(entry, at), "ITEM_NOT_ENOUGH")
	if b := view(at); b.Used[first] != 11 || b.Tickets != 0 {
		t.Fatal(b)
	}
	if b := view(at + season.Day); len(b.Used) != 0 {
		t.Fatal("daily counter not reset")
	}
	entry.Ticket = false
	expectCode(t, enter(entry, c.End(1)-1), "SEASON_CLOSED")
	expectCode(t, enter(entry, c.End(1)), "SEASON_CLOSED")
	resume := func(now int64) {
		_, err := st.SeenActivity(ctx, id, store.LoginRecord{At: now}, season.DayStart(now, 0))
		if err != nil {
			t.Fatal(err)
		}
	}
	box := func(now int64) int {
		entries, err := st.RewardBox(ctx, id, now)
		if err != nil {
			t.Fatal(err)
		}
		return len(entries)
	}
	resume(c.End(1))
	before := box(c.End(1))
	resume(c.End(1) + 100)
	if b := view(c.End(1) + 100); len(b.Awards) != 1 || b.Awards[0].Week != 1 || b.Week != 2 || before == 0 || box(b.Now) != before {
		t.Fatal(b)
	}
	resume(c.Until)
	b := view(c.Until)
	if len(b.Awards) != 2 || b.Awards[1].Week != 0 || b.Open {
		t.Fatal(b)
	}
	if b.Positions[0].Grade == 0 && b.Awards[1].Emblem != 8763 {
		t.Fatal(b.Awards)
	}
}

func TestCompetitiveTiebreaksUseTheSameOrderAsTheBoard(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	ids, _ := messengerAccounts(t, db, 4)
	c := season.Contest(508, 0)
	at := c.From + 60000
	for i, id := range ids {
		datatest.Exec(t, db, "INSERT INTO contest_standings (season_id,week_id,account_id,points,elapsed_ms,updated_at) VALUES (508,3,?,34567,?,?)", id, []int{200000, 199990, 199990, 199990}[i], at+[]int64{0, 51, 49, 49}[i])
	}
	for i, id := range ids {
		b, err := st.ContestView(ctx, id, 508, 3, at+21*season.Day)
		if err != nil {
			t.Fatal(err)
		}
		rank := b.Positions[3].Rank
		if rank < 1 || rank > len(b.Ranks) || !b.Ranks[rank-1].Me || b.Ranks[rank-1].Rank != rank {
			t.Fatalf("personal rank %d did not match board %+v", rank, b.Ranks)
		}
		if i == 0 && rank != 4 || i == 1 && rank != 3 || i >= 2 && rank > 2 {
			t.Fatalf("tie %d was number %d", i, rank)
		}
	}
}

package store_test

import (
	"context"
	"fmt"
	"kartsim/internal/data/career"
	"kartsim/internal/data/datatest"
	"kartsim/internal/data/lottery"
	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
	"testing"
	"time"
)

func storyFixture(t *testing.T) (*store.Store, string, *int64, func(int, int) store.StoryReceipt) {
	t.Helper()
	db := datatest.MySQL(t)
	s := newGrantlessStore(db)
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	ctx := context.Background()
	now := time.Date(2026, 12, 26, 0, 0, 0, 0, time.UTC).UnixMilli()
	seq := 0
	clear := func(num, step int) store.StoryReceipt {
		t.Helper()
		st := season.Story.Chapter(num).Step(step)
		seq++
		req := store.StoryRun{Key: seasonID(seq), Chapter: num, Step: step, Track: st.Track, Start: now}
		if _, err := s.StartStory(ctx, id, req); err != nil {
			t.Fatalf("start %d/%d: %v", num, step, err)
		}
		elapsed := int64(60000)
		if st.Rival > 0 {
			elapsed = min(elapsed, st.Rival-1)
		}
		if st.Limit > 0 {
			elapsed = min(elapsed, st.Limit)
		}
		finish := store.StoryFinish{Key: req.Key, Track: st.Track, Elapsed: elapsed, Laps: st.Laps}
		if st.Kind == "Tracing" {
			finish.Laps = 0
		}
		_, err := s.FinishStory(ctx, id, now, finish)
		expectCode(t, err, "INVALID_STORY_RESULT")
		now += elapsed + 8000
		result, err := s.FinishStory(ctx, id, now, finish)
		if err != nil {
			t.Fatalf("finish %d/%d: %v", num, step, err)
		}
		if again, err := s.FinishStory(ctx, id, now, finish); err != nil || again != result {
			t.Fatal(again, err)
		}
		return result
	}
	return s, id, &now, clear
}
func TestStoryPandaFirstClear(t *testing.T) {
	s, id, now, clear := storyFixture(t)
	ctx := context.Background()
	ch := season.Story.Chapter(61)
	_, err := s.StartStory(ctx, id, store.StoryRun{Start: *now, Key: seasonID(1), Chapter: 61, Step: 20, Track: ch.Step(20).Track})
	expectCode(t, err, "STORY_LOCKED")
	for n := 1; n <= 20; n++ {
		r := clear(61, n)
		if !r.First || r.Reward == "" || r.Chapter != (n == 20) {
			t.Fatal(r)
		}
	}
	if r := clear(61, 20); r.First || r.Reward != "" {
		t.Fatal("duplicate prize", r)
	}
	if r := clear(61, 1); r.First || r.Reward != "" {
		t.Fatal("duplicate stock", r)
	}
	facts, err := s.CareerFacts(ctx, id, *now)
	if err != nil || facts.Counters[career.ChapterCounter(61)] != 1 || !facts.Emblems[8881] || !facts.Emblems[8880] || facts.Lucci != store.DefaultStartingLucci+10000 {
		t.Fatal(facts.Counters, facts.Emblems, facts.Lucci, err)
	}
	v, err := s.Story(ctx, id)
	if err != nil || len(v.Cleared["chapter_panda"]) != 20 || len(v.Best) != 20 {
		t.Fatal(v, err)
	}
	box, err := s.RewardBox(ctx, id, *now)
	if err != nil || len(box) != 17 {
		t.Fatal(len(box), err)
	}
	d, _ := lottery.Default()
	for _, entry := range box {
		if _, err = s.ClaimRewardBox(ctx, d, id, []int64{entry.ID}, *now); err != nil {
			t.Fatal(entry, err)
		}
	}
	f, err := s.CareerFacts(ctx, id, *now)
	if err != nil || !f.Owned[3][1644] || !f.Owned[3][1645] || !f.Owned[52][138] || !f.Owned[9][1509] {
		t.Fatal(f.Owned, err)
	}
}
func TestStoryMultiplayerMeter(t *testing.T) {
	s, id, now, clear := storyFixture(t)
	ctx := context.Background()
	c := season.Story.Chapter(19)
	for i := 1; i <= 2; i++ {
		clear(19, i)
	}
	st := c.Step(3)
	_, err := s.StartStory(ctx, id, store.StoryRun{Key: seasonID(50), Chapter: 19, Step: 3, Track: "", Start: *now})
	expectCode(t, err, "INVALID_STORY_STEP")
	race := func(i, n int, verified bool) {
		*now += 100000
		elapsed := 93000
		_, _, err = s.SaveSettlement(ctx, store.Settlement{RaceID: fmt.Sprintf("%s-%d", id, i), RoomID: "story", CreatedAt: *now, SeasonVerified: verified,
			Snapshot: "{}", Results: []store.SettledResult{{PlayerID: id, Name: "r", ElapsedMs: &elapsed, AccountID: id, Rank: 1, DistanceMeters: n}}})
		if err != nil {
			t.Fatal(err)
		}
	}
	race(0, 50000, false)
	race(1, 32000, true)
	race(1, 32000, true)
	v, err := s.Story(ctx, id)
	if err != nil || len(v.Cleared[c.Name]) != 2 || v.Goals[st.Key(c.ID)] != 32000 {
		t.Fatal(v, err)
	}
	race(2, 18000, true)
	v, err = s.Story(ctx, id)
	f, _ := s.CareerFacts(ctx, id, *now)
	if err != nil || len(v.Cleared[c.Name]) != 3 || f.Exp < 150 {
		t.Fatal(v, f.Exp, err)
	}
	clear(19, 4)
}
func TestStoryForkAndSeparateChapter(t *testing.T) {
	s, id, now, clear := storyFixture(t)
	ctx := context.Background()
	try := func(ch, n int, code string) {
		step := season.Story.Chapter(ch).Step(n)
		_, err := s.StartStory(ctx, id, store.StoryRun{Start: *now, Key: seasonID(90), Chapter: ch, Step: n, Track: step.Track})
		expectCode(t, err, code)
	}
	try(38, 1, "STORY_LOCKED")
	for i := 1; i <= 10; i++ {
		clear(37, i)
	}
	try(37, 11, "STORY_LOCKED")
	clear(37, 12)
}

func TestStoryEscapeBeforeFirstLap(t *testing.T) {
	s, id, now, clear := storyFixture(t)
	ctx := context.Background()
	step := season.Story.Chapter(15).Step(1)
	if step.Kind != "Escape" || step.Minimum <= 12000 {
		t.Fatal("expected pirate_R01 escape with a longer full-course minimum")
	}
	run := store.StoryRun{Key: seasonID(52), Chapter: 15, Step: 1, Track: step.Track, Start: *now}
	if _, err := s.StartStory(ctx, id, run); err != nil {
		t.Fatal(err)
	}
	finish := store.StoryFinish{Key: run.Key, Track: step.Track, Elapsed: 12000, Laps: 0}
	_, err := s.FinishStory(ctx, id, *now, finish)
	expectCode(t, err, "INVALID_STORY_RESULT")
	*now += 16000
	finish.Laps = step.Laps
	_, err = s.FinishStory(ctx, id, *now, finish)
	expectCode(t, err, "INVALID_STORY_RESULT")
	finish.Laps = 0
	result, err := s.FinishStory(ctx, id, *now, finish)
	if err != nil || !result.First || result.Reward == "" {
		t.Fatalf("early escape: %+v %v", result, err)
	}
	if again, err := s.FinishStory(ctx, id, *now, finish); err != nil || again != result {
		t.Fatal(again, err)
	}
	if full := clear(15, 1); full.First || full.Reward != "" {
		t.Fatal("a subsequent full race should not award the same prize twice", full)
	}
}

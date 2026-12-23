package api

import (
	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
	"testing"
	"time"
)

func TestStoryHTTP(t *testing.T) {
	clock := newFakeClock(time.Date(2026, 12, 26, 0, 0, 0, 0, time.UTC))
	h := newHarness(t, harnessOptions{mysql: true, now: clock.now})
	h.get("/api/story", nil).expect(t, 401, "LOGIN_REQUIRED")
	h.post("/api/story/start", struct{}{}, nil).expect(t, 401, "LOGIN_REQUIRED")
	h.post("/api/story/finish", struct{}{}, nil).expect(t, 401, "LOGIN_REQUIRED")
	_, _, token := h.messengerUser()
	headers := bearerHeader(token)
	_, _, other := h.messengerUser()
	second := bearerHeader(other)
	var view struct {
		Progress store.StoryView
		Steps    map[int]storyInfo
	}
	h.get("/api/story?chapter=61", headers).expect(t, 200, "").json(t, &view)
	if len(view.Progress.Cleared) != 0 || len(view.Steps) != 20 || view.Steps[20].Emblem != 8881 {
		t.Fatal(view)
	}
	step := season.Story.Chapter(61).Step(1)
	start := map[string]any{"chapter": 61, "step": 1, "track": step.Track}
	h.post("/api/story/start", map[string]any{"chapter": 61, "step": 1, "track": "fake"}, headers).expect(t, 400, "INVALID_STORY_STEP")
	h.post("/api/story/start", map[string]any{"chapter": 999, "step": 1, "track": "fake"}, headers).expect(t, 400, "INVALID_STORY_STEP")
	var run store.StoryRun
	h.post("/api/story/start", start, headers).expect(t, 200, "").json(t, &run)
	first := run.Key
	h.post("/api/story/start", start, headers).expect(t, 200, "").json(t, &run)
	clock.advance(2 * time.Minute)
	result := store.StoryFinish{Key: first, Track: run.Track, Elapsed: 60000, Laps: step.Laps}
	h.post("/api/story/finish", result, headers).expect(t, 409, "STORY_RUN_EXPIRED")
	result.Key = run.Key
	h.post("/api/story/finish", result, second).expect(t, 409, "STORY_RUN_EXPIRED")
	for _, bad := range []store.StoryFinish{
		{Key: run.Key, Track: run.Track, Elapsed: step.Minimum - 1, Laps: step.Laps},
		{Key: run.Key, Track: run.Track, Elapsed: step.Limit + 1, Laps: step.Laps},
		{Key: run.Key, Track: "fake", Elapsed: 60000, Laps: step.Laps},
		{Key: run.Key, Track: run.Track, Elapsed: 60000, Laps: 0},
	} {
		h.post("/api/story/finish", bad, headers).expect(t, 409, "INVALID_STORY_RESULT")
	}
	for range 2 {
		var r store.StoryReceipt
		h.post("/api/story/finish", result, headers).expect(t, 200, "").json(t, &r)
		if !r.First || r.Reward != view.Steps[1].Reward || r.Key != run.Key {
			t.Fatal(r)
		}
	}
	result.Elapsed++
	h.post("/api/story/finish", result, headers).expect(t, 409, "REQUEST_ID_CONFLICT")
	h.get("/api/story", headers).expect(t, 200, "").json(t, fresh(&view))
	if len(view.Progress.Cleared["chapter_panda"]) != 1 || view.Progress.Best["61.1"] != 60000 {
		t.Fatal(view)
	}
	h.get("/api/story", second).expect(t, 200, "").json(t, fresh(&view))
	if len(view.Progress.Cleared) != 0 || len(view.Progress.Best) != 0 {
		t.Fatal(view)
	}
}

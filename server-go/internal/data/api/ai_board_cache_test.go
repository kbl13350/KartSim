package api

import (
	"context"
	"sync"
	"sync/atomic"
	"testing"

	"kartsim/internal/data/store"
)

func TestAIBoardScopeAndFallback(t *testing.T) {
	h := newHarness(t, harnessOptions{})
	var c aiBoardCache
	f := store.AIRunFilter{TrackID: "village_R01", Status: "finished", Page: 1, PageSize: 10}
	reads := 0
	get := func(filter store.AIRunFilter, want int) {
		t.Helper()
		rows, total, err := c.list(t.Context(), h.api.cache, filter, func(context.Context, store.AIRunFilter) ([]store.AIRun, int, error) {
			reads++
			return []store.AIRun{{ID: int64(reads)}}, 1, nil
		})
		if err != nil || total != 1 || len(rows) != 1 || int(rows[0].ID) != want || rows[0].Self {
			t.Fatalf("want load %d, got %v %v", want, rows, err)
		}
		rows[0].Self = true
	}
	get(f, 1)
	get(f, 1)
	c.changed(f.TrackID, "pending")
	c.changed("differentTrack", "finished")
	get(f, 1)
	mine := f
	mine.AccountID = "owner"
	get(mine, 2)
	all := f
	all.TrackID = ""
	get(all, 3)
	c.changed(f.TrackID, "pending", "finished")
	get(f, 4)
	get(mine, 5)
	get(all, 6)
	c.reset()
	get(f, 7)
	h.redis.SetError("ERR simulated outage")
	get(f, 8)
	c.changed(f.TrackID, "finished")
	get(f, 9)
	h.redis.SetError("")
}

func TestAIBoardConcurrentLoadAndLateFill(t *testing.T) {
	h := newHarness(t, harnessOptions{})
	var c aiBoardCache
	f := store.AIRunFilter{TrackID: "village_R01", Status: "finished", Page: 1, PageSize: 10}
	var reads atomic.Int32
	started, release := make(chan struct{}), make(chan struct{})
	read := func(ctx context.Context, _ store.AIRunFilter) ([]store.AIRun, int, error) {
		id := reads.Add(1)
		if id == 1 {
			close(started)
			select {
			case <-release:
			case <-ctx.Done():
				return nil, 0, ctx.Err()
			}
		}
		return []store.AIRun{{ID: int64(id)}}, 1, nil
	}
	get := func(want int64) {
		rows, total, err := c.list(t.Context(), h.api.cache, f, read)
		if err != nil || total != 1 || len(rows) != 1 || rows[0].ID != want || rows[0].Self {
			t.Errorf("wrong generation for %d: %v %v", want, rows, err)
			return
		}
		rows[0].Self = true
	}
	var old, burst sync.WaitGroup
	old.Go(func() { get(1) })
	<-started
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	if _, _, err := c.list(ctx, h.api.cache, f, read); err != context.Canceled {
		t.Errorf("waiter err=%v", err)
	}
	c.changed(f.TrackID, "finished")
	for range 64 {
		burst.Go(func() { get(2) })
	}
	burst.Wait()
	close(release)
	old.Wait()
	get(2)
	if reads.Load() != 2 {
		t.Fatalf("unexpected DB reads: %d", reads.Load())
	}
}

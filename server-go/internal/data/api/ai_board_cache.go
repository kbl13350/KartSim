package api

import (
	"context"
	"encoding/json"
	"fmt"
	"slices"
	"sync"
	"time"

	"kartsim/internal/data/cache"
	"kartsim/internal/data/store"
)

// One data service owns all leaderboard writes. An opaque generation per
// track/status keeps obsolete pages unreachable even when Redis is down or a
// pre-write request completes late. A new process starts with fresh IDs.
type aiBoardCache struct {
	mu          sync.Mutex
	generations map[aiScope]string
	loading     map[string]*aiLoad
}

type aiScope struct{ track, status string }

type aiPage struct {
	Rows  []store.AIRun
	Total int
}

type aiLoad struct {
	done chan struct{}
	page aiPage
	err  error
}

func (c *aiBoardCache) reset() {
	c.mu.Lock()
	defer c.mu.Unlock()
	clear(c.generations) // a nickname changed, including on existing pages
}

// A new pending upload leaves finished boards hot. A result affects both
// its old and new state. Empty filters span all tracks or all statuses.
func (c *aiBoardCache) changed(track string, statuses ...string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	for _, t := range []string{track, ""} {
		delete(c.generations, aiScope{t, ""})
		for _, s := range statuses {
			delete(c.generations, aiScope{t, s})
		}
	}
}

func (c *aiBoardCache) key(f store.AIRunFilter) string {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.generations == nil {
		c.generations = make(map[aiScope]string)
	}
	scope := aiScope{f.TrackID, f.Status}
	gen := c.generations[scope]
	if gen == "" {
		gen = newUUID()
		c.generations[scope] = gen
	}
	return fmt.Sprintf("ai-board:v1:%s:%d:%d:%d:%d:%d:%s", gen, f.Laps, f.Speed, f.Booster, f.PageSize, f.Page, f.AccountID)
}

type aiPageReader func(context.Context, store.AIRunFilter) ([]store.AIRun, int, error)

// Coalesce simultaneous misses, including while Redis is unavailable. Every
// caller gets its own copy because listAIRuns sets Self and TrackName in place.
func (c *aiBoardCache) list(ctx context.Context, redis *cache.Cache, f store.AIRunFilter, read aiPageReader) ([]store.AIRun, int, error) {
	key := c.key(f)
	c.mu.Lock()
	if active := c.loading[key]; active != nil {
		c.mu.Unlock()
		select {
		case <-ctx.Done():
			return nil, 0, ctx.Err()
		case <-active.done:
			return slices.Clone(active.page.Rows), active.page.Total, active.err
		}
	}
	if c.loading == nil {
		c.loading = make(map[string]*aiLoad)
	}
	call := &aiLoad{done: make(chan struct{})}
	c.loading[key] = call
	c.mu.Unlock()
	defer func() {
		c.mu.Lock()
		delete(c.loading, key)
		close(call.done)
		c.mu.Unlock()
	}()
	// A disconnected first requester must not cancel the shared read for
	// other players. Bound the work even if every waiter goes away.
	loadCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 3*time.Second)
	defer cancel()
	if data, ok := redis.Get(loadCtx, key); ok {
		var page aiPage
		if json.Unmarshal([]byte(data), &page) == nil && page.Rows != nil && len(page.Rows) <= f.PageSize && page.Total >= len(page.Rows) {
			call.page = page
			return slices.Clone(page.Rows), page.Total, nil
		}
	}
	// Only lightweight rows are cached. File downloads always resolve their
	// ID in MySQL. Expiry just reclaims superseded and unvisited pages.
	call.page.Rows, call.page.Total, call.err = read(loadCtx, f)
	if call.err == nil && (len(call.page.Rows) > 0 || f.Page == 1) {
		ttl := time.Hour
		if len(call.page.Rows) == 0 {
			ttl = 2 * time.Minute
		}
		if data, err := json.Marshal(call.page); err == nil {
			redis.Fill(loadCtx, key, string(data), ttl)
		}
	}
	return slices.Clone(call.page.Rows), call.page.Total, call.err
}

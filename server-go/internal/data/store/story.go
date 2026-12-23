package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strings"

	"kartsim/internal/data/career"
	"kartsim/internal/data/economy"
	"kartsim/internal/data/quest"
	"kartsim/internal/data/season"
	"kartsim/internal/shared/apierr"
)

var (
	errStoryStep   = apierr.New(http.StatusBadRequest, "INVALID_STORY_STEP")
	errStoryLocked = apierr.New(http.StatusConflict, "STORY_LOCKED")
	errStoryRun    = apierr.New(http.StatusConflict, "STORY_RUN_EXPIRED")
	errStoryResult = apierr.New(http.StatusConflict, "INVALID_STORY_RESULT")
)

type StoryView struct {
	Cleared map[string][]int `json:"cleared"`
	Goals   map[string]int64 `json:"goals"`
	Best    map[string]int64 `json:"best"`
}
type StoryRun struct {
	Key     string `json:"key"`
	Chapter int    `json:"chapter"`
	Step    int    `json:"step"`
	Track   string `json:"track"`
	Start   int64  `json:"start"`
}
type StoryFinish struct {
	Key     string `json:"key"`
	Track   string `json:"track"`
	Elapsed int64  `json:"elapsedMs"`
	Laps    int    `json:"laps"`
}
type StoryReceipt struct {
	StoryFinish
	First   bool   `json:"first"`
	Chapter bool   `json:"chapterComplete"`
	Reward  string `json:"reward,omitempty"`
}
type storyState struct {
	StoryView
	Active *StoryRun     `json:"active,omitempty"`
	Last   *StoryReceipt `json:"last,omitempty"`
}

func readStory(ctx context.Context, q queryer, id string, lock bool) (storyState, bool, error) {
	s := storyState{StoryView: StoryView{Cleared: map[string][]int{}, Goals: map[string]int64{}, Best: map[string]int64{}}}
	query := "SELECT progress_json FROM story_progress WHERE account_id=?"
	if lock {
		query += " FOR UPDATE"
	}
	var raw string
	err := q.QueryRowContext(ctx, query, id).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return s, false, nil
	}
	if err != nil {
		return s, false, err
	}
	if err = json.Unmarshal([]byte(raw), &s); err != nil {
		return s, false, err
	}
	return s, true, nil
}
func (s *Store) Story(ctx context.Context, id string) (StoryView, error) {
	v, _, err := readStory(ctx, s.db, id, false)
	return v.StoryView, err
}
func (s *storyState) save(l *ledger) error {
	raw, err := json.Marshal(s)
	if err != nil {
		return err
	}
	_, err = l.tx.ExecContext(l.ctx, `INSERT INTO story_progress(account_id,progress_json,updated_at) VALUES(?,?,?) AS newrow
   ON DUPLICATE KEY UPDATE progress_json=newrow.progress_json,updated_at=newrow.updated_at`, l.accountID, string(raw), l.now)
	return err
}
func (s *storyState) done(ch *season.Chapter) bool {
	if ch == nil {
		return false
	}
	for _, id := range s.Cleared[ch.Name] {
		if step := ch.Step(id); step != nil && step.Final {
			return true
		}
	}
	return false
}
func (s *storyState) available(ch *season.Chapter, step *season.StoryStep) bool {
	for _, id := range ch.Required {
		if !s.done(season.Story.Chapter(id)) {
			return false
		}
	}
	cleared := s.Cleared[ch.Name]
	if slices.Contains(cleared, step.ID) {
		return true
	}
	for _, other := range step.Other {
		if slices.Contains(cleared, other) {
			return false
		}
	}
	for _, pre := range step.Pre {
		if slices.Contains(cleared, pre) {
			return true
		}
	}
	return len(step.Pre) == 0
}

// One current single-player challenge per account. The server chooses the
// receipt key, expected course, prerequisites, opponent limit and rewards.
func (s *Store) StartStory(ctx context.Context, id string, run StoryRun) (StoryRun, error) {
	ch := season.Story.Chapter(run.Chapter)
	step := ch.Step(run.Step)
	if step == nil || step.Goal > 0 || run.Key == "" || !strings.EqualFold(run.Track, step.Track) {
		return StoryRun{}, errStoryStep
	}
	run.Track = step.Track
	err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		l, err := s.lockLedger(ctx, tx, id, run.Start)
		if err != nil {
			return err
		}
		v, _, err := readStory(ctx, tx, id, true)
		if err != nil {
			return err
		}
		if !v.available(ch, step) {
			return errStoryLocked
		}
		if l.exp < step.MinExp {
			return errExpRequired
		}
		v.Active = &run
		return v.save(l)
	})
	return run, err
}
func (s *Store) FinishStory(ctx context.Context, id string, now int64, in StoryFinish) (StoryReceipt, error) {
	var result StoryReceipt
	err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		result = StoryReceipt{}
		l, err := s.lockLedger(ctx, tx, id, now)
		if err != nil {
			return err
		}
		v, _, err := readStory(ctx, tx, id, true)
		if err != nil {
			return err
		}
		if v.Last != nil && v.Last.Key == in.Key {
			if v.Last.StoryFinish != in {
				return errRequestIDReuse
			}
			result = *v.Last
			return nil
		}
		run := v.Active
		if run == nil || in.Key != run.Key || now < run.Start || now-run.Start > 2*60*60*1000 {
			return errStoryRun
		}
		ch := season.Story.Chapter(run.Chapter)
		step := ch.Step(run.Step)
		if step == nil || !strings.EqualFold(step.Track, in.Track) || !step.ValidTime(in.Elapsed) ||
			now-run.Start < in.Elapsed || in.Laps < 0 || in.Laps > step.Laps || step.Kind != "Tracing" && in.Laps != step.Laps {
			return errStoryResult
		}
		if !v.available(ch, step) {
			return errStoryLocked
		}
		result.StoryFinish = in
		if err := v.clear(l, ch, step, &result); err != nil {
			return err
		}
		v.Active = nil
		v.Last = &result
		return v.save(l)
	})
	return result, err
}

func (v *storyState) clear(l *ledger, ch *season.Chapter, step *season.StoryStep, r *StoryReceipt) error {
	ctx, tx, id, now := l.ctx, l.tx, l.accountID, l.now
	key := step.Key(ch.ID)
	if r.Elapsed > 0 && (v.Best[key] == 0 || r.Elapsed < v.Best[key]) {
		v.Best[key] = r.Elapsed
	}
	r.First = !slices.Contains(v.Cleared[ch.Name], step.ID)
	before := v.done(ch)
	if r.First {
		v.Cleared[ch.Name] = append(v.Cleared[ch.Name], step.ID)
		slices.Sort(v.Cleared[ch.Name])
		text := fmt.Sprintf("故事模式 · 第 %d 章 第 %d 关", ch.ID, step.ID)
		if step.Stock > 0 {
			if err := rewardStocks(ctx, tx, id, "story", text, []int{step.Stock}, season.Story.Rewards, now); err != nil {
				return err
			}
		}
		if step.Emblem > 0 {
			if _, err := grantEmblem(ctx, tx, id, step.Emblem, "story", ch.ID*10000+step.ID, now); err != nil {
				return err
			}
		}
		if step.Lucci > 0 {
			if _, err := l.add(economy.Lucci, step.Lucci, "story", key, text); err != nil {
				return err
			}
		}
		if step.Exp > 0 {
			if _, _, err := l.addExp(step.Exp, "story", key, text); err != nil {
				return err
			}
		}
		r.Reward = step.Reward
	}
	r.Chapter = step.Final
	if !before && step.Final {
		if err := addCounters(ctx, tx, id, map[string]int64{career.ChapterCounter(ch.ID): 1}, now); err != nil {
			return err
		}
	}
	// A replay can count during a later event. First-clear prizes and the
	// permanent chapter achievement remain unique.
	if step.Final {
		if err := seasonProgress(ctx, tx, id, now, season.Signal{Kind: "chapter", Chapter: ch.ID}); err != nil {
			return err
		}
	}
	return seasonProgress(ctx, tx, id, now, season.Signal{Kind: "story", Chapter: ch.ID, Key: key})
}

// Multiplayer steps advance exclusively from accepted game-node settlements.
// Take the set of unlocked steps before evaluating a race, so two dependent
// goals cannot use the same result. A player who has not started a story
// never gets a row or an unsolicited reward.
func (s *Store) storyRace(ctx context.Context, tx *sql.Tx, id string, r quest.Race, now int64) error {
	v, found, err := readStory(ctx, tx, id, true)
	if err != nil || !found {
		return err
	}
	type goal struct {
		ch   *season.Chapter
		step *season.StoryStep
		gain int64
	}
	var open []goal
	for _, chapterID := range season.Story.Goals {
		c := season.Story.Chapter(chapterID)
		for i := range c.Steps {
			st := &c.Steps[i]
			if st.Goal <= 0 || slices.Contains(v.Cleared[c.Name], st.ID) || !v.available(c, st) {
				continue
			}
			n := int64(1)
			switch st.Kind {
			case "finish":
				if !r.Finished {
					continue
				}
			case "distance":
				n = r.Meters
			case "drive":
			default:
				continue
			}
			if n > 0 {
				open = append(open, goal{c, st, n})
			}
		}
	}
	if len(open) == 0 {
		return nil
	}
	l, err := s.lockLedger(ctx, tx, id, now)
	if err != nil {
		return err
	}
	for _, g := range open {
		if g.step.MinExp > l.exp {
			continue
		}
		key := g.step.Key(g.ch.ID)
		v.Goals[key] = min(g.step.Goal, v.Goals[key]+g.gain)
		if v.Goals[key] == g.step.Goal {
			if err := v.clear(l, g.ch, g.step, &StoryReceipt{}); err != nil {
				return err
			}
		}
	}
	return v.save(l)
}

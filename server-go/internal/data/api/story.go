package api

import (
	"net/http"
	"strconv"

	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
)

type storyInfo struct {
	Reward string `json:"reward"`
	Goal   int64  `json:"goal,omitempty"`
	Kind   string `json:"kind,omitempty"`
	MinExp int64  `json:"minExp,omitempty"`
	Emblem int    `json:"emblem,omitempty"`
}

func (a *API) storyView(w http.ResponseWriter, r *http.Request) error {
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	view, err := a.store.Story(r.Context(), account.ID)
	if err != nil {
		return err
	}
	info := map[int]storyInfo{}
	if id := r.URL.Query().Get("chapter"); id != "" {
		n, _ := strconv.Atoi(id)
		c := season.Story.Chapter(n)
		if c != nil {
			for _, step := range c.Steps {
				info[step.ID] = storyInfo{Reward: step.Reward, Goal: step.Goal, Kind: step.Kind, MinExp: step.MinExp, Emblem: step.Emblem}
			}
		}
	}
	w.Header().Set("Cache-Control", "no-store")
	return writeJSON(w, 200, map[string]any{"progress": view, "steps": info})
}
func (a *API) startStory(w http.ResponseWriter, r *http.Request) error {
	var req struct {
		Chapter int    `json:"chapter"`
		Step    int    `json:"step"`
		Track   string `json:"track"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		return err
	}
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	if err = a.accountWrite(r.Context(), account.ID); err != nil {
		return err
	}
	run, err := a.store.StartStory(r.Context(), account.ID, store.StoryRun{
		Key: newUUID(), Chapter: req.Chapter, Step: req.Step, Track: req.Track, Start: a.nowMillis(),
	})
	if err != nil {
		return err
	}
	return writeJSON(w, 200, run)
}
func (a *API) finishStory(w http.ResponseWriter, r *http.Request) error {
	var req store.StoryFinish
	if err := decodeJSON(w, r, &req); err != nil {
		return err
	}
	account, err := a.signedIn(r)
	if err != nil {
		return err
	}
	if _, err = requestID(req.Key); err != nil {
		return err
	}
	if err = a.accountWrite(r.Context(), account.ID); err != nil {
		return err
	}
	receipt, err := a.store.FinishStory(r.Context(), account.ID, a.nowMillis(), req)
	if err != nil {
		return err
	}
	return writeJSON(w, 200, receipt)
}

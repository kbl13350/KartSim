package season

import (
	_ "embed"
	"encoding/json"
	"fmt"
)

//go:embed story.json
var rawStory []byte

type StoryStep struct {
	ID, Stock, Emblem, Laps                         int
	Track, Kind, Reward                             string
	Exp, Lucci, Limit, Rival, MinExp, Goal, Minimum int64
	Final                                           bool
	Pre, Other                                      []int
}
type Chapter struct {
	Name     string
	ID       int
	Required []int
	Steps    []StoryStep
}
type StoryTable struct {
	Chapters []Chapter
	Rewards  map[int]Reward
	byID     map[int]*Chapter
	Goals    []int
}

var Story StoryTable

func init() {
	if err := json.Unmarshal(rawStory, &Story); err != nil {
		panic(err)
	}
	if err := Story.index(); err != nil {
		panic(err)
	}
}
func (t *StoryTable) index() error {
	t.byID = map[int]*Chapter{}
	for i := range t.Chapters {
		c := &t.Chapters[i]
		if c.Name == "" || t.byID[c.ID] != nil || len(c.Steps) == 0 {
			return fmt.Errorf("invalid chapter %d", c.ID)
		}
		t.byID[c.ID] = c
		hasGoals := false
		final := false
		for j := range c.Steps {
			s := &c.Steps[j]
			if s.ID < 1 || c.Step(s.ID) != s || s.Exp < 0 || s.Lucci < 0 || s.Stock != 0 && len(t.Rewards[s.Stock].Items) == 0 ||
				s.Kind == "" || s.Goal == 0 && (s.Track == "" || s.Laps <= 0 || s.Minimum < 1000 || !s.ValidTime(s.Minimum)) || s.Limit < 0 || s.Rival < 0 {
				return fmt.Errorf("invalid chapter %s step %d", c.Name, s.ID)
			}
			for _, key := range append(append([]int{}, s.Pre...), s.Other...) {
				if c.Step(key) == nil {
					return fmt.Errorf("unknown step %d in chapter %d", key, c.ID)
				}
			}
			final = final || s.Final
			hasGoals = hasGoals || s.Goal > 0
		}
		if !final {
			return fmt.Errorf("no ending in chapter %s", c.Name)
		}
		if hasGoals {
			t.Goals = append(t.Goals, c.ID)
		}
	}
	return nil
}
func (t *StoryTable) Chapter(id int) *Chapter { return t.byID[id] }
func (c *Chapter) Step(id int) *StoryStep {
	if c != nil {
		for i := range c.Steps {
			if c.Steps[i].ID == id {
				return &c.Steps[i]
			}
		}
	}
	return nil
}
func (s *StoryStep) Key(chapter int) string { return fmt.Sprintf("%d.%d", chapter, s.ID) }
func (s *StoryStep) ValidTime(elapsed int64) bool {
	if s.Goal > 0 || elapsed < s.Minimum || elapsed > 1800000 || s.Limit > 0 && elapsed > s.Limit || s.Rival > 0 && elapsed >= s.Rival {
		return false
	}
	return true
}

// ValidFinish keeps the full-course bound for finishes at the line. A chase
// can end earlier when the player passes the rival or opens the required gap.
func (s StoryStep) ValidFinish(elapsed int64, laps int) bool {
	if laps < 0 || laps > s.Laps {
		return false
	}
	if laps < s.Laps {
		if s.Rival <= 0 || (s.Kind != "Tracing" && s.Kind != "Escape") {
			return false
		}
		// Keep the 1 s floor from route-time.mjs and the proportion of the
		// full-course minimum for the laps actually driven. Only this copy
		// of the step changes, so old clients reporting all laps are unaffected.
		s.Minimum = max(1000, s.Minimum*int64(laps)/int64(s.Laps))
	}
	return s.ValidTime(elapsed)
}

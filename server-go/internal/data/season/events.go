// Package season contains release schedules and the rules shared by the
// account service, game settlement and the activity screens.
package season

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"time"
)

//go:embed events.json
var rawEvents json.RawMessage

func Catalog() json.RawMessage { return rawEvents }

var Beijing = time.FixedZone("Beijing", 8*3600)

const Day = int64(24 * time.Hour / time.Millisecond)

func DayStart(now int64, hour int) int64 {
	t := time.UnixMilli(now).In(Beijing).Add(-time.Duration(hour) * time.Hour)
	return time.Date(t.Year(), t.Month(), t.Day(), hour, 0, 0, 0, Beijing).UnixMilli()
}

type Period struct{ From, Until int64 }

func (p Period) Active(now int64) bool {
	return (p.From == 0 || now >= p.From) && (p.Until == 0 || now < p.Until)
}

type Item struct {
	Category, ItemID, Count, Days int
	Name                          string
}
type Reward struct {
	StockID int
	Name    string
	Items   []Item
}
type Offer struct {
	Period
	ID, Group, Label, Reset string
	Limit, Order            int
	Costs                   []Item
	Stocks                  []int
}
type Task struct {
	Period
	ID, Kind, Target, Pre, Criterion, Emblem, Grade, Game int
	Shortcut, Difficulty                                  int
	Retry                                                 bool
	Group, Name, Desc, Reset, Rule                        string
	Goal                                                  int64
	Stocks                                                []int
}
type Level struct {
	Level, Points   int
	Stocks, Upgrade []int
}
type PassTrack struct {
	Kind        string
	Item, Price int
	Stages      []Level
}
type PassQuest struct {
	ID, Kind, Goal, Points int
	Desc                   string
}
type Pass struct {
	Period
	ID     int
	Name   string
	Tracks []PassTrack
	Days   [][]PassQuest
}
type Timed struct {
	Period
	ID, Start, End, Minutes, Winners int
	Stocks, All                      []int
}

func (t Timed) Bounds(now int64) (int64, int64) {
	day := DayStart(now, 0)
	return max(t.From, day+int64(t.Start)*60000), min(t.Until, day+int64(t.End)*60000)
}

type Promise struct {
	Period
	Target  string
	Choices []struct {
		Days   int
		Stages []Level
	}
}
type Events struct {
	Version string
	Pass    Pass
	Tasks   []Task
	Offers  []Offer
	Rewards map[int]Reward
	Attend  struct {
		Period
		ID     int
		Goals  []int64
		Stages []Level
	}
	Back struct {
		Period
		ID, Days, Offline int
		Stages            []Level
		Cost              Item
	}
	Online  []Timed
	Jackpot Timed
	Pixel   struct {
		Period
		Cost   Item
		Stages []Level
	}
	Campaign       CampaignData
	Promises       []Promise
	PromiseWelcome []int
}

var Data Events

func init() {
	if err := json.Unmarshal(rawEvents, &Data); err != nil {
		panic(err)
	}
	if err := Data.Validate(); err != nil {
		panic(err)
	}
}

func (d *Events) Validate() error {
	if err := d.Campaign.validate(); err != nil {
		return err
	}
	ids := map[string]bool{}
	check := func(key string, idsToCheck []int) error {
		if ids[key] {
			return fmt.Errorf("duplicate season key %s", key)
		}
		ids[key] = true
		for _, id := range idsToCheck {
			r, ok := d.Rewards[id]
			if !ok || len(r.Items) == 0 {
				return fmt.Errorf("season %s unresolved stock %d", key, id)
			}
			for _, item := range r.Items {
				if item.Count <= 0 || item.Category <= 0 || item.Days < 0 {
					return fmt.Errorf("invalid grant %d", id)
				}
			}
		}
		return nil
	}
	for _, o := range d.Offers {
		if len(o.Costs) == 0 || len(o.Stocks) == 0 || o.Limit < 0 {
			return fmt.Errorf("bad offer %s", o.ID)
		}
		for _, c := range o.Costs {
			if c.Count <= 0 || c.ItemID <= 0 {
				return fmt.Errorf("invalid cost for %s", o.ID)
			}
		}
		if err := check(o.ID, o.Stocks); err != nil {
			return err
		}
	}
	for _, level := range d.Back.Stages {
		if level.Level < 1 || len(level.Stocks) == 0 {
			return fmt.Errorf("bad wish milestone")
		}
		if err := check(fmt.Sprintf("wish%d", level.Level), level.Stocks); err != nil {
			return err
		}
	}
	for _, t := range d.Tasks {
		if t.Goal <= 0 || len(t.Stocks) == 0 && t.Emblem == 0 {
			return fmt.Errorf("bad task %d", t.ID)
		}
		if err := check(fmt.Sprintf("quest%d", t.ID), t.Stocks); err != nil {
			return err
		}
	}
	for _, track := range d.Pass.Tracks {
		last := -1
		for i, l := range track.Stages {
			if l.Level != i+1 || l.Points <= last {
				return fmt.Errorf("bad pass stage %s %d", track.Kind, l.Level)
			}
			last = l.Points
			if err := check(fmt.Sprintf("pass%s%d", track.Kind, l.Level), l.Stocks); err != nil {
				return err
			}
		}
	}
	return nil
}
func (d *Events) Offer(key string) *Offer {
	for i := range d.Offers {
		if d.Offers[i].ID == key {
			return &d.Offers[i]
		}
	}
	return nil
}
func (p Pass) Track(key string) *PassTrack {
	for i := range p.Tracks {
		if p.Tracks[i].Kind == key {
			return &p.Tracks[i]
		}
	}
	return nil
}
func (t *PassTrack) Level(points int) int {
	n := 0
	for _, s := range t.Stages {
		if points < s.Points {
			break
		}
		n = s.Level
	}
	return n
}

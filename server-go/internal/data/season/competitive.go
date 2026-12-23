package season

import (
	_ "embed"
	"encoding/json"
	"time"
)

//go:embed competitive.json
var rawCompetitive json.RawMessage

func CompetitiveCatalog() json.RawMessage { return rawCompetitive }

type CompetitiveTrack struct {
	Time    int64
	Bonuses []struct {
		Type          string
		Count, Points int
	}
}
type CompetitiveSlot struct {
	Track  string
	Engine int
}
type CompetitiveWeek struct {
	ID, Daily int
	Slots     []CompetitiveSlot
}
type CompetitivePrize struct {
	Grade, Emblem int
	Stocks        []int
}
type CompetitiveSeason struct {
	Period
	ID, Chapter, Number, Bonus int
	Fee                        int64
	Ticket                     struct{ Category, ItemID, Count int }
	Weeks                      []CompetitiveWeek
	Prizes                     [][]CompetitivePrize // season, then weeks 1..4
}

var Competitive struct {
	Speed, MaxReports int
	Seasons           []CompetitiveSeason
	Tracks            map[string]CompetitiveTrack
	Grades            []struct{ Grade, Rank, Percent int }
	Rewards           map[int]Reward
}

func init() {
	if err := json.Unmarshal(rawCompetitive, &Competitive); err != nil {
		panic(err)
	}
	if len(Competitive.Grades) != 26 || Competitive.Speed != 7 || Competitive.MaxReports < 1 {
		panic("invalid competitive grade table")
	}
	var end int64
	for _, c := range Competitive.Seasons {
		if c.From < end || len(c.Weeks) != 4 || len(c.Prizes) != 5 || c.Fee <= 0 || c.Ticket.Count <= 0 ||
			c.Until-DayStart(c.From, 0) != 28*Day || time.UnixMilli(c.From).In(Beijing).Weekday() != time.Thursday {
			panic("invalid competitive season")
		}
		end = c.Until
		for i, w := range c.Weeks {
			if w.ID != i+1 || w.Daily < 1 || len(w.Slots) != 3 {
				panic("invalid competitive week")
			}
			seen := map[string]bool{}
			for _, slot := range w.Slots {
				t := Competitive.Tracks[slot.Track]
				if seen[slot.Track] || t.Time <= 0 || len(t.Bonuses) != 4 || slot.Engine < 1 {
					panic("invalid competitive track")
				}
				seen[slot.Track] = true
			}
		}
		for _, rewards := range c.Prizes {
			if len(rewards) != 6 {
				panic("invalid competitive rewards")
			}
			for i, r := range rewards {
				if i != r.Grade || len(r.Stocks) == 0 {
					panic("invalid competitive prize")
				}
				for _, id := range r.Stocks {
					if len(Competitive.Rewards[id].Items) == 0 {
						panic("invalid competitive stock")
					}
				}
			}
		}
	}
}
func Contest(id int, now int64) *CompetitiveSeason {
	for i := range Competitive.Seasons {
		s := &Competitive.Seasons[i]
		if id == s.ID || id == 0 && (s.Active(now) || s.From > now || now < s.Until+7*Day) {
			return s
		}
	}
	if id == 0 && len(Competitive.Seasons) > 0 {
		return &Competitive.Seasons[len(Competitive.Seasons)-1]
	}
	return nil
}

// Each set ends Wednesday at midnight. No starts or changes to the
// standings in the last two hours (stage_stringBag.competitiveRankingTimeMsg).
func (s CompetitiveSeason) End(week int) int64 {
	if week == 0 {
		return s.Until
	}
	return DayStart(s.From, 0) + int64(week)*7*Day
}
func (s CompetitiveSeason) Week(now int64) int {
	if now < s.From {
		return 1
	}
	return min(len(s.Weeks), 1+int((now-DayStart(s.From, 0))/(7*Day)))
}
func (s CompetitiveSeason) Open(now int64) bool {
	return s.Active(now) && now < s.End(s.Week(now))-int64(2*time.Hour/time.Millisecond)
}
func (s CompetitiveSeason) Slot(week int, track string) (CompetitiveSlot, bool) {
	if week >= 1 && week <= len(s.Weeks) {
		for _, slot := range s.Weeks[week-1].Slots {
			if slot.Track == track {
				return slot, true
			}
		}
	}
	return CompetitiveSlot{}, false
}
func ContestGrade(rank, total int) int {
	if rank <= 0 || rank > total {
		return -1
	}
	for _, g := range Competitive.Grades {
		if rank <= g.Rank || int64(rank)*10000 <= int64(total)*int64(g.Percent) {
			return g.Grade
		}
	}
	return -1
}

// The 25 numbered divisions are five groups of five below Legend.
func ContestGroup(grade int) int {
	if grade <= 0 {
		return grade
	}
	return (grade + 4) / 5
}

type ContestDrive struct {
	Record  int `json:"record"`
	Booster int `json:"booster"`
	Crash   int `json:"crash"`
	Points  int `json:"points"`
	Grade   int `json:"grade"`
}

// The shipped data specifies a reference time and driving bonuses, but
// does not contain the server's time curve. Keep the local conversion here.
// A reference-time run scores 10,000 before bonuses. Letter grades use the
// ratio of the time score to that reference (SSS / SS / S / A / B).
func (t CompetitiveTrack) Score(ms int64, crashes, boosters int) ContestDrive {
	if ms <= 0 || t.Time <= 0 {
		return ContestDrive{}
	}
	d := ContestDrive{Record: int(10000 * t.Time / ms), Grade: 5}
	for i, bound := range []int{11000, 10500, 10000, 9000} {
		if d.Record >= bound {
			d.Grade = i + 1
			break
		}
	}
	for _, b := range t.Bonuses {
		switch b.Type {
		case "booster":
			if boosters >= b.Count {
				d.Booster = max(d.Booster, b.Points)
			}
		case "crash":
			if crashes < b.Count {
				d.Crash = max(d.Crash, b.Points)
			}
		}
	}
	d.Points = d.Record + d.Crash + d.Booster
	return d
}

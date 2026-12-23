package season

import "fmt"

type BattleTeam struct {
	Period
	ID, Level int
	Title     string
	Riders    []struct {
		Character, Kart int
		Name            string
	}
}
type BattleCourse struct {
	ID      string
	Laps    int
	Minimum int64
}
type CampaignData struct {
	Period
	ID                          int
	Teams                       []BattleTeam
	Courses                     []BattleCourse
	Points, Thresholds, Factors []int
	Levels                      [][]struct{ SpeedCm, UseGap, UseProb, SaGap, SaProb int }
}

func (c CampaignData) Team(id int) *BattleTeam {
	for i := range c.Teams {
		if c.Teams[i].ID == id {
			return &c.Teams[i]
		}
	}
	return nil
}
func (c CampaignData) Course(id string) *BattleCourse {
	for i := range c.Courses {
		if c.Courses[i].ID == id {
			return &c.Courses[i]
		}
	}
	return nil
}
func (c CampaignData) Level(bp int) int {
	for i, threshold := range c.Thresholds {
		if bp < threshold {
			return i
		}
	}
	return len(c.Thresholds) - 1
}
func (c CampaignData) validate() error {
	if len(c.Teams) == 0 || c.Team(c.ID) == nil || len(c.Points) != 8 || len(c.Thresholds) != 30 || len(c.Factors) != 3 || len(c.Courses) == 0 {
		return fmt.Errorf("incomplete campaign rules")
	}
	for i, t := range c.Teams {
		if c.Team(t.ID) != &c.Teams[i] || t.Title == "" || len(t.Riders) != 4 || t.Level < 0 || t.Level >= len(c.Levels) || len(c.Levels[t.Level]) != len(c.Thresholds) {
			return fmt.Errorf("invalid team %d", t.ID)
		}
		for _, r := range t.Riders {
			if r.Character < 1 || r.Kart < 1 || r.Name == "" {
				return fmt.Errorf("invalid opponent team %d", t.ID)
			}
		}
	}
	for i, r := range c.Courses {
		if c.Course(r.ID) != &c.Courses[i] || r.Laps < 1 || r.Minimum < 1000 {
			return fmt.Errorf("invalid campaign course %s", r.ID)
		}
	}
	return nil
}

package competition

import (
	_ "embed"
	"encoding/json"
	"math"
	"slices"
	"time"
)

const (
	TierSpeed = "tierSpeed"
	TierItem  = "tierItem"
	TierSize  = 8
)

type TierWindow struct{ From, Until int64 }

func (w TierWindow) Contains(now int64) bool { return w.From <= now && now < w.Until }

type TierSeason struct {
	TierWindow
	ID, Previous, DailyHour int
	Mode                    string
	Period, Reward          TierWindow
}
type TierGame struct {
	Channel, Name string
	Levels        [][]string
}
type tierRules struct {
	Seasons       []TierSeason
	Games         map[string]TierGame
	Grades        []struct{ MinMP, Rank int }
	Classes       []int
	Groups        []struct{ MinMP, GroupID int }
	Obstacle      struct{ LimitCount, Duration int }
	ExcludedKarts []int
	Tick          int
	Formula       struct {
		PT    struct{ Count, Multiple int }
		CR    struct{ Value, Div, MinC, MaxC int }
		Limit struct{ Min, Max int }
		P     struct{ ConstP int }
		DM    struct{ Value int }
		RT    struct{ ConstRA, ConstRB int }
		S     struct{ WinS, LooseS, TieS, Scale int }
		C     struct{ InitC, MinAddingC, MaxAddingC int }
		V     struct{ ConstV1, ConstV2, ConstV3, ConstV4, ConstV5 int }
	}
}

//go:embed tier.json
var tierData []byte
var Tiers tierRules
var tierZone = time.FixedZone("Beijing", 8*3600)

func init() {
	if err := json.Unmarshal(tierData, &Tiers); err != nil {
		panic(err)
	}
	if len(Tiers.Grades) != 26 || len(Tiers.Groups) == 0 || Tiers.Tick <= 0 || Tiers.Formula.PT.Count < 1 || Tiers.Formula.S.Scale == 0 || Tiers.Formula.P.ConstP == 0 || Tiers.Formula.CR.Div == 0 || len(Tiers.Seasons) != 4 {
		panic("invalid tier rules")
	}
	for _, s := range Tiers.Seasons {
		g := s.Game()
		if !IsTier(s.Mode) || g.Channel == "" || len(g.Levels) != 5 || s.From >= s.Until || s.Until > s.Reward.From || s.Reward.From >= s.Reward.Until || s.Reward.Until > s.Period.Until {
			panic("invalid tier season")
		}
		for _, tracks := range g.Levels {
			if len(tracks) == 0 {
				panic("empty tier track pool")
			}
		}
	}
}
func IsTier(mode string) bool { return mode == TierSpeed || mode == TierItem }
func TierByID(id int) *TierSeason {
	for i := range Tiers.Seasons {
		if Tiers.Seasons[i].ID == id {
			return &Tiers.Seasons[i]
		}
	}
	return nil
}
func (s *TierSeason) Open(now int64) bool {
	return s != nil && s.Contains(now) && time.UnixMilli(now).In(tierZone).Hour() >= s.DailyHour
}
func (s *TierSeason) Game() TierGame { return Tiers.Games[s.Mode] }
func (g TierGame) HasTrack(id string) bool {
	for _, list := range g.Levels {
		if slices.Contains(list, id) {
			return true
		}
	}
	return false
}

// Slot 0 represents an owned system kart (including the starter practice kart).
func ValidTierKart(id int) bool {
	return id >= 0 && !slices.Contains(Tiers.ExcludedKarts, id)
}
func TierGroup(mp int) int {
	group := 0
	for _, v := range Tiers.Groups {
		if mp >= v.MinMP {
			group = v.GroupID
		}
	}
	return group
}

// Grade 1 is the highest. The track table groups diamond and king together.
func TierGrade(mp int) int {
	for i := len(Tiers.Grades) - 1; i >= 0; i-- {
		v := Tiers.Grades[i]
		if mp >= v.MinMP {
			return len(Tiers.Grades) - v.Rank
		}
	}
	return len(Tiers.Grades)
}
func (g TierGame) Tracks(mp int) []string {
	for i, minMP := range Tiers.Classes {
		if mp >= minMP {
			return g.Levels[min(len(g.Levels)-1, len(Tiers.Classes)-1-i)]
		}
	}
	return g.Levels[0]
}
func InitialTierMP(previous int) int {
	if previous <= 0 {
		return Tiers.Formula.DM.Value
	}
	cr := Tiers.Formula.CR
	return cr.Value + min(cr.MaxC, max(cr.MinC, (previous-cr.Value)/cr.Div))
}

type TierResult struct {
	MP, Games, Rank, Streak int
	Finished                bool
}

// The client provides constants and bands, but no server calculation.
// Use pairwise Elo, a fixed non-finish penalty and a win-streak bonus.
// All eight changes use the same pre-race scores.
func TierChange(entry TierResult, field []TierResult) int {
	f := Tiers.Formula
	if !entry.Finished {
		return f.Limit.Min
	}
	diff := 0.0
	for _, op := range field {
		if op.Rank == entry.Rank {
			continue
		}
		outcome := f.S.LooseS
		if !op.Finished || entry.Rank < op.Rank {
			outcome = f.S.WinS
		}
		expected := 1 / (1 + math.Pow(10, float64(op.MP-entry.MP)/float64(f.P.ConstP)))
		diff += float64(outcome)/float64(f.S.Scale) - expected
	}
	k := min(f.C.MaxAddingC, max(f.C.MinAddingC, f.C.InitC/max(1, entry.MP)))
	change := int(math.Round(diff*float64(k))) + f.RT.ConstRB - f.RT.ConstRA*(entry.Rank-1)
	if entry.Games < f.PT.Count {
		change *= f.PT.Multiple
	}
	if entry.Rank == 1 {
		bonuses := []int{f.V.ConstV1, f.V.ConstV2, f.V.ConstV3, f.V.ConstV4, f.V.ConstV5}
		change += bonuses[min(len(bonuses)-1, max(0, entry.Streak))]
	}
	return min(f.Limit.Max, max(f.Limit.Min, change))
}

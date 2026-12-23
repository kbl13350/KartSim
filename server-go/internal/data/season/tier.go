package season

import (
	_ "embed"
	"encoding/json"

	"kartsim/internal/shared/competition"
)

//go:embed tier.json
var tierCatalog json.RawMessage

func TierCatalog() json.RawMessage { return tierCatalog }

type TierPrize struct {
	Levels []struct{ Grade, Stock, Reach int }
	Ranks  []struct{ Rank, Stock int }
}

var Tier struct {
	Prizes  map[int]TierPrize
	Rewards map[int]Reward
}

func init() {
	if err := json.Unmarshal(tierCatalog, &Tier); err != nil {
		panic(err)
	}
	for _, s := range competition.Tiers.Seasons {
		p := Tier.Prizes[s.ID]
		if len(p.Levels) != len(competition.Tiers.Grades) || len(p.Ranks) == 0 {
			panic("incomplete tier rewards")
		}
		for i, level := range p.Levels {
			if level.Grade != i+1 || len(Tier.Rewards[level.Stock].Items) == 0 || len(Tier.Rewards[level.Reach].Items) == 0 {
				panic("bad tier level")
			}
		}
		prev := 0
		for _, rank := range p.Ranks {
			if rank.Rank <= prev || len(Tier.Rewards[rank.Stock].Items) == 0 {
				panic("bad tier rank")
			}
			prev = rank.Rank
		}
	}
}
func (p TierPrize) SeasonReward(peak, rank int) []int {
	stocks := []int{p.Levels[competition.TierGrade(peak)-1].Stock}
	for _, row := range p.Ranks {
		if rank > 0 && rank <= row.Rank {
			return append(stocks, row.Stock)
		}
	}
	return stocks
}

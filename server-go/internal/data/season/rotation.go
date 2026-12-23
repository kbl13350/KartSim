package season

import (
	_ "embed"
	"encoding/json"

	"kartsim/internal/shared/competition"
)

//go:embed rotation.json
var rotationPrizes []byte
var Rotation struct{ Rewards map[int]Reward }

func init() {
	if err := json.Unmarshal(rotationPrizes, &Rotation); err != nil {
		panic(err)
	}
	for _, m := range competition.RotationSchedule.Modes {
		for _, t := range m.Tasks {
			if t.Type < 1 || t.Type > 5 || t.Limit <= 0 || t.Stock > 0 && len(Rotation.Rewards[t.Stock].Items) == 0 || t.Stock+t.RP+t.Lucci == 0 {
				panic("invalid rotation mission")
			}
		}
	}
}

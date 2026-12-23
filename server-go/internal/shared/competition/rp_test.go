package competition

import (
	"math/rand/v2"
	"strconv"
	"testing"
)

func TestDrawSlots(t *testing.T) {
	rng := rand.New(rand.NewPCG(81, 10))
	for _, game := range []string{SpeedRP, ItemRP} {
		p := RP(game)
		seen := map[[2]int]bool{}
		for range 5000 {
			draw := p.Draw(rng.IntN)
			if draw.KartID < 1 || draw.Items["3"] != draw.KartID || draw.Items["52"] != draw.FlyingPetID || draw.Level < 1 || (!draw.Lucky && len(draw.Items) != 1) {
				t.Fatal(draw)
			}
			own := map[string]int{"3": 2, "52": 6, "21": 11, "8": 1, "9": 8, "1": 3, "10": 1000}
			d := RPDraws{Ruleset: RPRules, Draws: map[string]RPRoll{"me": draw}}
			d.Apply("me", own)
			if own["10"] != 0 || own["1"] != 3 || own["3"] != draw.KartID || own["21"] != draw.Items["21"] || own["9"] != draw.Items["9"] || own["7"] != 0 {
				t.Fatal(own, draw)
			}
			for key, id := range draw.Items {
				var slot int
				for _, s := range p.Pool {
					if s.ID == id && key == strconv.Itoa(s.Category) {
						slot = s.Category
						break
					}
				}
				if slot == 0 {
					t.Fatal(key, id)
				}
				seen[[2]int{slot, id}] = true
			}
		}
		if len(seen) != len(p.Pool) {
			t.Fatal(game, len(seen), len(p.Pool))
		}
	}
}

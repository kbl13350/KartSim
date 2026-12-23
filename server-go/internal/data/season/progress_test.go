package season

import (
	"slices"
	"testing"
)

// Exercise the exported IDs, not a second copy of the client type switch.
// A valid signal here is from one completed operation or one race settlement.
func TestSeasonTaskSignals(t *testing.T) {
	tasks := make(map[int]Task)
	for _, q := range Data.Tasks {
		tasks[q.ID] = q
	}
	hit := map[int]bool{}
	check := func(e Signal, want int64, ids ...int) {
		t.Helper()
		for _, id := range ids {
			q, ok := tasks[id]
			if !ok {
				t.Errorf("unknown task %d", id)
				continue
			}
			if got := q.Gain(e); got != want {
				t.Errorf("task %d %q got %d, want %d for %+v", id, q.Desc, got, want, e)
			}
			if want > 0 {
				hit[id] = true
			}
		}
	}
	speed := Signal{Kind: "race", Rank: 3, Finished: true, Meters: 1345, Boosts: 7}
	check(speed, 1, 1, 3, 4, 2198, 2202, 2203)
	check(speed, 7, 8)
	check(speed, 1345, 6, 7, 2187, 2194, 2197, 2208, 2209)
	check(speed, 0, 2, 5, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 22, 23, 2178, 2188, 2189, 2190, 2191, 2193, 2195, 2196, 2199, 2200, 2201, 2204, 2210, 2211)
	unfinished := speed
	unfinished.Finished = false
	check(unfinished, 0, 3, 4, 2203)
	item := Signal{Kind: "race", Item: true, Finished: true, Rank: 1, WaterUses: 4, WaterHits: 3, RocketHits: 2, Track: "panda_I01"}
	check(item, 1, 2, 5)
	check(item, 4, 2189)
	check(item, 3, 2201)
	check(item, 2, 2200)
	check(item, 0, 1, 4, 8, 22, 23, 2190)
	item.Crazy = true
	item.Track = "forest_I01__crz"
	check(item, 1, 22, 23)
	check(item, 0, 2189)
	item.Finished = false
	check(item, 1, 22)
	check(item, 0, 23)
	speed.Team = true
	speed.Won = true
	check(speed, 1, 11, 13, 15, 2199)
	check(speed, 0, 1, 2, 4, 5, 8, 12, 14, 16, 18, 2187, 2198)
	speed.Item = true
	check(speed, 1, 12, 14, 16)
	check(speed, 0, 11, 13, 15, 18)
	speed.Item = false
	speed.Infinite = true
	check(speed, 1, 10, 2211)
	check(speed, 0, 9, 11, 13, 15, 2196, 2199, 2210)
	speed.Team = false
	check(speed, 1, 9, 2196, 2210)
	check(speed, 0, 1, 8, 10, 2198, 2211)
	check(Signal{Kind: "race", Flag: true}, 1, 17)
	check(Signal{Kind: "race", Flag: true}, 0, 18, 2204)
	check(Signal{Kind: "race", Flag: true, Won: true, Rotation: true}, 1, 17, 18, 2204)
	check(Signal{Kind: "race", RP: true}, 1, 2193)
	check(Signal{Kind: "race", Team: true, RP: true}, 0, 2193)
	check(Signal{Kind: "race", Tier: true}, 1, 2178)
	check(Signal{Kind: "race", Kart: 1644, Track: "panda_R02"}, 1, 2188, 2190)
	check(Signal{Kind: "race", Kart: 1645}, 1, 2188)
	check(Signal{Kind: "race", Balloon: 1509, Meters: 123}, 123, 2191)
	check(Signal{Kind: "campaign", Finished: true, Won: true, Difficulty: 2, Campaign: 6}, 1, 24, 25, 26, 27, 28, 2195, 2206, 2207)
	check(Signal{Kind: "campaign", Finished: true, Campaign: 6}, 0, 25, 27, 28, 2195, 2207)
	check(Signal{Kind: "campaign", Finished: true, Difficulty: 2, Campaign: 5}, 0, 2195)
	check(Signal{Kind: "competitive", Grade: 3}, 1, 29, 30, 31, 32)
	check(Signal{Kind: "competitive", Grade: 4}, 0, 30, 33, 34)
	check(Signal{Kind: "competitive", Grade: 5}, 0, 30, 31)
	check(Signal{Kind: "competitive", Grade: 0}, 0, 30, 31, 32)
	check(Signal{Kind: "ranked"}, 1, 33, 34)
	check(Signal{Kind: "practice"}, 1, 41)
	check(Signal{Kind: "practice"}, 0, 42, 29, 33, 34)
	check(Signal{Kind: "practice", AllGoals: true}, 1, 42)
	check(Signal{Kind: "story", Key: "61.2"}, 1, 35, 36, 37)
	for id, chapter := range map[int]int{38: 54, 39: 55, 40: 57, 2192: 61} {
		check(Signal{Kind: "chapter", Chapter: chapter}, 1, id)
		check(Signal{Kind: "chapter", Chapter: chapter + 1}, 0, id)
	}
	check(Signal{Kind: "equipPart", Grade: 8, Slot: 6}, 1, 44, 45)
	check(Signal{Kind: "equipPart", Grade: 9, Slot: 5}, 0, 45)
	check(Signal{Kind: "equipPart", Grade: 7, Slot: 6}, 0, 44, 45)
	check(Signal{Kind: "scrapKart", Grade: 8}, 1, 46)
	check(Signal{Kind: "scrapPart", Grade: 8}, 1, 48)
	check(Signal{Kind: "enhance", Grade: 8}, 0, 49)
	check(Signal{Kind: "enhance", Grade: 9}, 1, 49)
	check(Signal{Kind: "friend", Key: "other"}, 1, 50, 51, 52)
	check(Signal{Kind: "couple"}, 1, 53)
	check(Signal{Kind: "createClub"}, 1, 54)
	check(Signal{Kind: "joinClub"}, 1, 55)
	check(Signal{Kind: "donation", Amount: 10000}, 10000, 56, 57)
	check(Signal{Kind: "license", Grade: 3}, 1, 77, 78, 79)
	check(Signal{Kind: "license", Grade: 2}, 0, 79)
	check(Signal{Kind: "expedition"}, 1, 2205)
	missing := []int{}
	for _, q := range Data.Tasks {
		if !hit[q.ID] {
			missing = append(missing, q.ID)
		}
		check(Signal{}, 0, q.ID)
	}
	slices.Sort(missing)
	if len(tasks) != 81 || len(missing) != 0 {
		t.Errorf("got %d tasks, untested %v", len(tasks), missing)
	}
}

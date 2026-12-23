package itemmode

import (
	"slices"
	"testing"

	"kartsim/internal/shared/competition"
)

func TestSpecialItemTables(t *testing.T) {
	for _, tc := range []struct {
		game, mode string
		allowed    []int
	}{
		{competition.MiniGround, TableTeam, []int{8, 25, 113, 18, 11}},
		{competition.MiniBoost, TableIndividual, []int{6, 14, 5, 24, 18}},
		{competition.FlagIndividual, TableIndividual, []int{10, 7, 5, 6, 2, 11, 15, 16, 17, 18, 19}},
		{competition.FlagTeam, TableTeam, []int{10, 7, 5, 6, 2, 11, 15, 16, 17, 18, 19}},
		{competition.DuoItem, TableTeam, []int{8, 114, 10, 12, 2, 33, 3, 113, 127, 7, 9, 4, 111, 6, 5, 109, 110, 11, 13}},
	} {
		r, err := NewRace(defaultData(t), tc.mode, []Member{{ID: "a"}, {ID: "b"}}, nil, Options{Gameplay: tc.game})
		if err != nil {
			t.Fatal(err)
		}
		if r.TableKind() != tc.mode {
			t.Fatal(tc.game)
		}
		for _, tab := range []*Table{r.table, r.changer} {
			drawn := []int{}
			for _, e := range tab.Entries {
				if e.High+e.Mid+e.Low+e.Top > 0 {
					drawn = append(drawn, e.Idx)
					if !r.data.raceItem(e.Idx) {
						t.Fatal(e)
					}
				}
			}
			if !slices.Equal(drawn, tc.allowed) {
				t.Fatal(tc.game, drawn)
			}
		}
	}
}
func TestFlagKartRollingBombs(t *testing.T) {
	pick := 0
	for _, entry := range rotation.Tables["flag"].Entries {
		if entry.Idx == RollingBomb {
			break
		}
		pick += entry.Weight(GroupTop)
	}
	for want, karts := range map[int][]int{
		RollingBomb:         {0},
		RollingCokeBomb:     {42, 43, 69, 77, 96, 400, 401},
		RollingInfectedBomb: {55, 142, 432, 55055, 55432},
	} {
		for _, kart := range karts {
			r, err := NewRace(defaultData(t), TableIndividual, []Member{{ID: "a", Equipment: Equipment{Kart: kart}}, {ID: "b"}}, &picks{values: []int{pick, 0}}, Options{Gameplay: competition.FlagIndividual})
			if err != nil {
				t.Fatal(err)
			}
			grant, _, _ := r.Cube("a", 1, 0, order("a", "b"))
			if grant.ItemID != want {
				t.Errorf("kart %d received %d, want %d", kart, grant.ItemID, want)
			}
		}
	}
}

func TestRocket5UsesAndSwap(t *testing.T) {
	r := soloRace(t, nil)
	give(r, "p1", Rocket5, Ghost)
	for i := 0; i < 5; i++ {
		res, err := r.UseItem(UseRequest{PlayerID: "p1", TargetID: "p2", ItemID: Rocket5, Standings: order("p2", "p1"), Now: int64(i * 2000)})
		if err != nil || !slices.Equal(res.Use.Targets, []string{"p2"}) {
			t.Fatal(err, res)
		}
		if i == 2 {
			s := &r.racers["p1"].slots
			if !s.Swap() || !s.Swap() {
				t.Fatal("swap")
			}
		}
	}
	if id, ok := r.racers["p1"].slots.First(); !ok || id != Ghost {
		t.Fatal("should have exhausted all five rounds")
	}
}

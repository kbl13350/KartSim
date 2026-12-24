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
		if i < 4 && !slices.Equal(r.Rounds("p1"), []int{4 - i, 0}) {
			t.Fatalf("shot %d: rounds %v", i+1, r.Rounds("p1"))
		}
		if i == 2 {
			s := &r.racers["p1"].slots
			if !s.Swap() || !slices.Equal(s.Rounds(), []int{0, 2}) || !s.Swap() {
				t.Fatal("swap")
			}
		}
	}
	if r.Rounds("p1") != nil {
		t.Fatal("rounds should be absent after the fifth shot")
	}
	if id, ok := r.racers["p1"].slots.First(); !ok || id != Ghost {
		t.Fatal("should have exhausted all five rounds")
	}
}

func TestMineRowsByMode(t *testing.T) {
	for _, tc := range []struct {
		game        string
		item, extra int
	}{
		{"", Mine, 2}, {"", WaterMine, 1}, {competition.FlagIndividual, Mine, 0},
		{competition.FlagTeam, Mine, 0}, {"", Banana, 0},
	} {
		r, err := NewRace(defaultData(t), TableIndividual, []Member{{ID: "a"}, {ID: "b"}}, nil, Options{Gameplay: tc.game})
		if err != nil {
			t.Fatal(err)
		}
		give(r, "a", tc.item, Shield)
		res, err := r.UseItem(UseRequest{PlayerID: "a", ItemID: tc.item, Point: &Point{10, 20, 30},
			Axis: &Point{0, 2, 0}, Standings: order("a", "b")})
		if err != nil || len(res.Use.Objects) != tc.extra {
			t.Fatalf("item %d, mode %q: %v %+v", tc.item, tc.game, err, res.Use)
		}
		if len(r.uses) != 1+tc.extra || r.racers["a"].uses[tc.item] != 1 || !slices.Equal(res.Slots, []int{Shield, Empty}) {
			t.Fatal("row must spend exactly one held item")
		}
		for i, part := range res.Use.Objects {
			wantY := []float64{15, 25}[i]
			if tc.item == WaterMine {
				if *res.Use.Point != (Point{10, 17, 30}) {
					t.Fatalf("left water mine: %+v", res.Use.Point)
				}
				wantY = 23
			}
			if *part.Point != (Point{10, wantY, 30}) {
				t.Fatalf("object %d: %+v", i, part.Point)
			}
			hit, fresh, err := r.Hit(HitRequest{VictimID: "b", UseID: part.ID, ItemID: tc.item, Result: ResultHit, Now: 600})
			if err != nil || !fresh || hit.Removed != (tc.item == Mine) {
				t.Fatalf("independent object %d: %+v %v", part.ID, hit, err)
			}
		}
	}
}

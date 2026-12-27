package lobby

import (
	"slices"
	"strconv"
	"testing"
)

func TestSpeedRandomTrackCards(t *testing.T) {
	for _, tc := range []struct {
		code, size      int
		inside, outside string
	}{
		{3, 17, "forest_I03", "village_R12"},
		{4, 21, "panda_R02", "forest_I03"},
		{5, 25, "china_R12", "panda_R02"},
		{6, 30, "china_R01", "abyss_R01"},
		{7, 31, "abyss_R01", "china_R01"},
		{0, 300, "forest_I01", "village_I11"},
		{8, 57, "nymph_I04", "forest_I01"}, // also draw beyond the 10-card preview
		{30, 45, "forest_I01_rvs", "tomb_R01_rvs"},
		{40, 144, "village_R01", "forest_I01"},
	} {
		t.Run(strconv.Itoa(tc.code), func(t *testing.T) {
			r := &room{gameplay: "ordinary", randomTrackCode: &tc.code}
			pool := randomTrackPool(r)
			if len(pool) != tc.size || !slices.Contains(pool, tc.inside) || slices.Contains(pool, tc.outside) {
				t.Fatalf("wrong pool for code %d: %v", tc.code, pool)
			}
			if tc.code == 6 || tc.code == 7 {
				for _, id := range []string{"village_R01", "desert_I01", "forest_I01", "ice_I03"} {
					if slices.Contains(pool, id) {
						t.Errorf("hard card still includes %s", id)
					}
				}
			}
			// Keep exactly one eligible track, then leave only an unrelated track open.
			l := New(Options{TrackEnabled: func(id string) bool { return id == tc.inside || id == tc.outside }})
			assertEqual(t, l.chooseTrack(r), tc.inside)
			l.trackEnabled = func(id string) bool { return id == tc.outside }
			assertEqual(t, l.chooseTrack(r), "")
		})
	}
}

func TestSpeedRandomTrackDifficultySurvivesHandoff(t *testing.T) {
	g := newGlobalLobby(t)
	players := g.home.connectN(2)
	r := g.home.create(players, "ordinary", "speedIndiCombine", 2)
	for _, code := range []int{3, 7} {
		r = g.home.command(players[0], map[string]any{"type": "random-track", "roomId": r["roomId"],
			"revision": r["revision"], "randomTrackCode": code})
	}
	r = g.home.joinAndReady(players, r)
	g.node.lobby.trackEnabled = func(id string) bool { return id == "ice_I01_rvs" || id == "village_R01" }
	g.home.must(players[0], map[string]any{"type": "start", "roomId": r["roomId"], "revision": r["revision"]})
	for i, player := range players {
		_, _, snapshot := g.enterNode("Player"+strconv.Itoa(i), g.raceHost(player)["ticket"].(string))
		assertEqual(t, snapshot["randomTrackCode"], 7)
		assertEqual(t, raceOf(snapshot)["trackId"], "ice_I01_rvs")
	}
}

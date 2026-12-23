package lobby

import (
	"testing"
	"time"

	"kartsim/internal/shared/competition"
)

func TestSeasonRPRaces(t *testing.T) {
	for _, gameplay := range []string{competition.SpeedRP, competition.ItemRP} {
		t.Run(gameplay, func(t *testing.T) {
			h := newHarness(t)
			pool := competition.RP(gameplay)
			h.wall = time.UnixMilli(pool.From - 1)
			h.tickets.WithClock(h.now)
			players := h.connectN(8)
			a := players[0]
			request := createRequest(map[string]any{"channelName": pool.Channel, "gameplay": gameplay})
			assertEqual(t, h.errorCode(a, request), "RP_CLOSED")
			h.advanceWall(time.Millisecond)
			room := h.create(players, gameplay, pool.Channel, 8)
			roomID := room["roomId"].(string)
			assertEqual(t, room["randomTrackCode"], 0)
			assertEqual(t, h.errorCode(a, map[string]any{"type": "track", "roomId": roomID, "trackId": "village_R01"}), "INVALID_TRACK")
			for _, track := range pool.Tracks {
				if err := h.lobby.validateTrack(h.lobby.rooms[roomID], track); err != nil {
					t.Fatalf("invalid track %s: %v", track, err)
				}
			}
			room = h.joinAndReady(players, room)
			start := map[string]any{"type": "start", "roomId": roomID, "revision": room["revision"]}
			h.wall = time.UnixMilli(pool.Until)
			assertEqual(t, h.errorCode(a, start), "RP_CLOSED")
			h.wall = time.UnixMilli(pool.Until - 1)
			snapshot := raceOf(h.command(a, start))
			rc := h.lobby.rooms[roomID].race
			if !pool.HasTrack(snapshot["trackId"].(string)) || (rc.items != nil) != (gameplay == competition.ItemRP) {
				t.Fatal("invalid race", snapshot["trackId"])
			}
			rp := object(snapshot["rp"])
			assertEqual(t, rp["ruleset"], competition.RPRules)
			if len(object(rp["draws"])) != 8 {
				t.Fatal("missing draws")
			}
			for i, player := range players {
				id := player.playerID
				roll := rc.seasonDraws.Draws[id]
				if roll.KartID == 0 || racerKart(rc, id) != roll.KartID || raceEquipment(rc, id, rc.rosterEquipment[i]).Kart != roll.KartID {
					t.Fatal("inconsistent equipment", id, roll)
				}
				if string(player.equipment) != string(rc.rosterEquipment[i]) {
					t.Fatal("original equipment changed")
				}
				if gameplay == competition.ItemRP {
					if (rc.items.Changers(id).Slot == 1) != (roll.Items["7"] == 1) {
						t.Fatal("wrong slot count", roll)
					}
					assertEqual(t, object(snapshot["item"])["table"], "indi")
				}
			}
		})
	}
}

func TestSeasonRPMismatchedGameplay(t *testing.T) {
	for _, mode := range []string{"ordinary", "rp", "item", "rpSpeed", "rpItem"} {
		for _, key := range []string{competition.SpeedRP, competition.ItemRP} {
			if ok := validateCreation(mode, competition.RP(key).Channel, "p3553", 8) == nil; ok != (mode == key) {
				t.Fatal(mode, key)
			}
		}
	}
}

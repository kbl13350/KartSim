package lobby

import (
	"testing"
	"time"

	"kartsim/internal/game/brawl"
)

func TestRepeatedRacesReleasePlayStateAndKeepPodium(t *testing.T) {
	h := newHarness(t)
	players := h.connectN(2)
	a, b := players[0], players[1]
	room := h.joinAndReady(players, h.create(players, "item", "itemIndiCombine", 2))
	roomID := room["roomId"].(string)
	for round := range 16 {
		if round > 0 {
			room = h.command(b, map[string]any{"type": "ready", "roomId": roomID,
				"revision": room["revision"], "ready": true})
		}
		room = h.command(a, map[string]any{"type": "start", "roomId": roomID, "revision": room["revision"]})
		id := raceOf(room)["raceId"].(string)
		for _, p := range players {
			h.must(p, loadedRequest(roomID, id))
		}
		h.clock.Advance(countdown + 15*time.Second)
		h.lobby.RelayMotion(a, progressFrame(id, 10, 123))
		h.must(a, finishRequest(roomID, id, 14_000))
		rc := h.lobby.rooms[roomID].race
		if rc.items == nil || rc.progress[a.playerID] != 123 {
			t.Fatal("play state lost while the second racer was still racing")
		}
		room = h.command(b, finishRequest(roomID, id, 15_000))
		if rc.items != nil || rc.progress != nil || rc.current != nil {
			t.Fatal("finished race still retains item or motion state")
		}
		records := h.recorder.settlements()
		if len(records) != round+1 || records[round].Results[0].DistanceMeters != 123 {
			t.Fatal("missing or incorrect settlement")
		}
		saved := raceOf(decodeObject(t, records[round].Snapshot))
		assertEqual(t, raceOf(room), saved)
		// A delayed item command still gets the usual race-phase error.
		assertEqual(t, h.errorCode(a, map[string]any{"type": "item", "roomId": roomID,
			"raceId": id, "action": "swap", "sequence": 1}), "RACE_NOT_RUNNING")
		h.must(a, map[string]any{"type": "award-motion", "roomId": roomID, "raceId": id, "motion": 3})
		assertEqual(t, h.sink(b).last(t)["type"], "award-motion")
		back := map[string]any{"type": "return-room", "roomId": roomID, "raceId": id}
		saved["returnedIds"] = []string{a.playerID}
		assertEqual(t, raceOf(h.command(a, back)), saved)
		room = h.command(b, back)
		assertEqual(t, room["phase"], "open")
	}
}

func TestBrawlReleasesSimulationAfterLastFrame(t *testing.T) {
	h := newHarness(t)
	host := h.connect("Host")
	room := h.brawlRace([]*Client{host}, brawl.Slots)
	roomID, id := room["roomId"].(string), raceOf(room)["raceId"].(string)
	h.clock.Advance(countdown + 15*time.Second)
	final := h.command(host, finishRequest(roomID, id, 15_000))
	assertEqual(t, final["phase"], "finished")
	before := h.sink(host).frameCount()
	h.clock.Advance(5 * time.Second)
	rc := h.lobby.rooms[roomID].race
	if rc.brawl.field == nil || h.sink(host).frameCount() <= before {
		t.Fatal("AI frames stopped before raceOverAt")
	}
	h.clock.Advance(2 * time.Second)
	if rc.brawl.field != nil || rc.brawl.positions != nil || rc.brawl.sent != nil {
		t.Fatal("podium still retains AI simulation or relay state")
	}
	assertEqual(t, decodeObject(t, encode(rc.snapshot())), raceOf(final))
}

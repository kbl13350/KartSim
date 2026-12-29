package lobby

import (
	"testing"
	"time"
)

func TestSoloRoomTimeout(t *testing.T) {
	for _, tc := range []struct{ name, password string }{{"public", ""}, {"locked", "2468"}} {
		t.Run(tc.name, func(t *testing.T) {
			h := newHarness(t)
			host := h.connect("Host")
			watcher := h.connect("Watcher")
			id := h.command(host, createRequest(map[string]any{"password": tc.password}))["roomId"].(string)
			rooms := func() map[string]any { return h.must(watcher, map[string]any{"type": "list-ordinary", "page": 0}) }

			h.clock.Advance(9 * time.Minute)
			h.command(host, map[string]any{"type": "changing", "roomId": id, "changing": true})
			h.clock.Advance(time.Minute - time.Millisecond)
			assertEqual(t, host.roomID, id)
			assertEqual(t, rooms()["total"], 1)
			h.clock.Advance(time.Millisecond)
			assertEqual(t, host.roomID, "")
			assertEqual(t, h.sink(host).last(t), map[string]any{"type": "left", "roomId": id, "code": "ROOM_IDLE_TIMEOUT"})
			assertEqual(t, rooms()["rooms"], []any{})
			assertEqual(t, h.errorCode(watcher, map[string]any{"type": "join", "roomId": id, "password": tc.password}), "ROOM_NOT_FOUND")
			// The host remains logged into the lobby and can immediately create again.
			h.command(host, createRequest(nil))
			assertEqual(t, rooms()["total"], 1)
		})
	}
}

func TestSoloRoomTimeoutRestartsAfterGuestLeaves(t *testing.T) {
	h := newHarness(t)
	host, guest := h.connect("Host"), h.connect("Guest")
	id := h.command(host, createRequest(nil))["roomId"].(string)
	h.clock.Advance(9 * time.Minute)
	h.command(guest, map[string]any{"type": "join", "roomId": id})
	h.clock.Advance(15 * time.Minute)
	assertEqual(t, guest.roomID, id)
	assertEqual(t, host.roomID, id)
	h.must(guest, leaveRequest(id))
	h.clock.Advance(10*time.Minute - time.Millisecond)
	assertEqual(t, host.roomID, id)
	h.clock.Advance(time.Millisecond)
	assertEqual(t, host.roomID, "")
}

func TestSoloRoomTimeoutRepeatedJoins(t *testing.T) {
	h := newHarness(t)
	host, guest := h.connect("Host"), h.connect("Guest")
	id := h.command(host, createRequest(nil))["roomId"].(string)
	for range 20 {
		h.clock.Advance(20 * time.Second)
		h.command(guest, map[string]any{"type": "join", "roomId": id})
		h.must(guest, leaveRequest(id))
	}
	// The original wake-up still runs, but only the last departure counts.
	assertEqual(t, h.clock.pending(), 1)
	h.clock.Advance(10*time.Minute - time.Millisecond)
	assertEqual(t, host.roomID, id)
	h.clock.Advance(time.Millisecond)
	assertEqual(t, host.roomID, "")
	assertEqual(t, h.clock.pending(), 0)
}

func TestSoloRoomTimeoutHostDisconnectAndKick(t *testing.T) {
	h := newHarness(t)
	host, guest := h.connect("Host"), h.connect("Guest")
	id := h.command(host, createRequest(nil))["roomId"].(string)
	h.clock.Advance(time.Minute)
	h.command(guest, map[string]any{"type": "join", "roomId": id})
	h.lobby.Disconnect(host)
	h.clock.Advance(9 * time.Minute)
	assertEqual(t, guest.roomID, id)
	other := h.connect("Other")
	h.command(other, map[string]any{"type": "join", "roomId": id})
	h.command(guest, map[string]any{"type": "kick", "roomId": id, "playerId": other.playerID})
	h.clock.Advance(10*time.Minute - time.Millisecond)
	assertEqual(t, guest.roomID, id)
	h.clock.Advance(time.Millisecond)
	assertEqual(t, guest.roomID, "")
	assertEqual(t, h.sink(other).last(t), map[string]any{"type": "left", "roomId": id})
}

func TestSoloRoomTimeoutWaitsForReturnFromNode(t *testing.T) {
	g := newGlobalLobby(t)
	h := g.home
	host := h.connect("Host")
	r := h.createBrawl(host, 8)
	id := host.roomID
	h.clock.Advance(9 * time.Minute)
	h.startBrawlRace(host, r)
	g.raceHost(host)
	h.clock.Advance(12 * time.Minute)
	assertEqual(t, host.roomID, id)
	h.lobby.ReturnHome(h.lobby.rooms[id].away.handoffID, nil, RaceErrorServerLost)
	h.clock.Advance(10*time.Minute - time.Millisecond)
	assertEqual(t, host.roomID, id)
	h.clock.Advance(time.Millisecond)
	assertEqual(t, host.roomID, "")
}

func TestSoloRoomTimeoutSkipsRaceAndResults(t *testing.T) {
	h := newHarness(t)
	players := h.connectN(2)
	host := players[0]
	id, raceID := h.startRace(players, "ordinary", "speedIndiCombine", 2)
	h.must(players[1], leaveRequest(id))
	h.clock.Advance(11 * time.Minute)
	assertEqual(t, host.roomID, id)
	h.command(host, finishRequest(id, raceID, 660000))
	h.clock.Advance(11 * time.Minute)
	assertEqual(t, host.roomID, id)
	h.command(host, map[string]any{"type": "return-room", "roomId": id, "raceId": raceID})
	h.clock.Advance(10*time.Minute - time.Millisecond)
	assertEqual(t, host.roomID, id)
	h.clock.Advance(time.Millisecond)
	assertEqual(t, host.roomID, "")
}

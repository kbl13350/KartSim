package lobby

import (
	"context"
	"fmt"
	"testing"
	"time"

	"kartsim/internal/shared/competition"
)

func tierRequest(id int) map[string]any { return map[string]any{"type": "tier-join", "season": id} }
func tierPlayers(h *harness, season int) []*Client {
	h.wall = time.UnixMilli(competition.TierByID(season).From)
	h.tickets.WithClock(h.now)
	var players []*Client
	for i := range 8 {
		c := h.connectGeared(fmt.Sprintf("Driver%d", i), fmt.Sprintf("acct%d", i), map[int]int{3: 1})
		v := h.must(c, tierRequest(season))
		assertEqual(h.t, v["waiting"], true)
		assertEqual(h.t, v["count"], i+1)
		assertEqual(h.t, v["mp"], 1499)
		players = append(players, c)
	}
	return players
}

func TestTierStartsOnlyWithEightAndClosesAfterResults(t *testing.T) {
	for _, id := range []int{80, 81, 82, 83} {
		t.Run(fmt.Sprint(id), func(t *testing.T) {
			h := newHarness(t)
			players := tierPlayers(h, id)
			a := players[0]
			assertEqual(t, h.errorCode(a, createRequest(nil)), "TIER_WAITING")
			h.must(a, map[string]any{"type": "tier-cancel"})
			h.clock.Advance(time.Second)
			if len(h.lobby.rooms) > 0 {
				t.Fatal("started with seven")
			}
			h.must(a, tierRequest(id))
			h.clock.Advance(time.Second)
			r := h.lobby.rooms[a.roomID]
			if r == nil || !validTierRoom(r) || r.phase != "loading" || r.race == nil || r.tierSeason != id ||
				(r.race.items != nil) != (id%2 == 1) {
				t.Fatal("invalid match", r)
			}
			snap := h.command(a, map[string]any{"type": "tier-status"})
			assertEqual(t, snap["tierSeason"], id)
			assertEqual(t, raceOf(snap)["tierSeason"], id)
			guest := h.connect("Guest")
			assertEqual(t, h.errorCode(guest, map[string]any{"type": "join", "roomId": r.id}), "TIER_MATCH_ONLY")
			assertEqual(t, h.must(guest, map[string]any{"type": "list-gameplay", "gameplay": r.gameplay, "page": 0})["total"], 0)
			assertEqual(t, h.errorCode(a, map[string]any{"type": "kick", "roomId": r.id}), "TIER_MATCH_ONLY")
			raceID := r.race.id
			for _, c := range players {
				h.must(c, map[string]any{"type": "loaded", "roomId": r.id, "raceId": raceID})
			}
			h.clock.Advance(countdown + 50*time.Second)
			for i, c := range players {
				h.must(c, map[string]any{"type": "finish", "elapsedMs": 50_000 + i, "roomId": r.id, "raceId": raceID})
			}
			if r.phase != "finished" || len(h.recorder.settlements()) != 1 {
				t.Fatal("settlement", r.phase)
			}
			for _, c := range players {
				left := h.must(c, map[string]any{"type": "return-room", "roomId": r.id, "raceId": raceID})
				if c.roomID != "" || left["type"] != "left" {
					t.Fatal("driver was not released after results")
				}
				if c == a {
					h.must(c, tierRequest(id))
					if c.tier == nil || r.race == nil {
						t.Fatal("driver cannot rematch independently")
					}
					h.must(c, map[string]any{"type": "tier-cancel"})
				}
			}
			if a.roomID != "" || len(h.lobby.rooms) != 0 {
				t.Fatal("still in room")
			}
		})
	}
}
func TestTierRestrictionsAndTimeout(t *testing.T) {
	h := newHarness(t)
	h.wall = time.UnixMilli(competition.TierByID(82).From - 1)
	h.tickets.WithClock(h.now)
	c := h.connectGeared("Alice", "a1", map[int]int{3: 1})
	assertEqual(t, h.errorCode(c, tierRequest(82)), "TIER_CLOSED")
	h.advanceWall(time.Millisecond)
	assertEqual(t, h.errorCode(h.connect("Guest"), tierRequest(82)), "TIER_LOGIN_REQUIRED")
	assertEqual(t, h.errorCode(h.connectGeared("Kart", "a2", map[int]int{3: 795}), tierRequest(82)), "TIER_KART")
	for range 5 {
		h.must(c, tierRequest(82))
		h.must(c, map[string]any{"type": "tier-cancel"})
	}
	assertEqual(t, h.errorCode(c, tierRequest(82)), "TIER_COOLDOWN")
	h.clock.Advance(3 * time.Minute)
	h.must(c, tierRequest(82))
	h.clock.Advance(queueDeadline)
	assertEqual(t, h.must(c, map[string]any{"type": "tier-status"})["code"], "TIER_TIMEOUT")
	h.must(c, tierRequest(82))
	h.advanceWall(14 * time.Hour)
	h.clock.Advance(time.Second)
	assertEqual(t, h.must(c, map[string]any{"type": "tier-status"})["code"], "TIER_CLOSED")
	h.advanceWall(10 * time.Hour)
	h.must(c, tierRequest(82))
	h.lobby.Disconnect(c)
	if len(h.lobby.tierWaiting) != 0 {
		t.Fatal("orphaned queue")
	}
}
func TestTierGroupExpansionAndLostPlayer(t *testing.T) {
	h := newHarness(t)
	players := tierPlayers(h, 82)
	h.must(players[7], map[string]any{"type": "tier-cancel"})
	h.lobby.tierRating = func(context.Context, string, int) (int, error) { return 3900, nil }
	h.must(players[7], tierRequest(82))
	h.clock.Advance(49 * time.Second)
	if len(h.lobby.rooms) != 0 {
		t.Fatal("matched before groups overlapped")
	}
	h.clock.Advance(time.Second)
	if len(h.lobby.rooms) != 1 {
		t.Fatal("failed to widen")
	}
	h.lobby.Disconnect(players[0])
	if len(h.lobby.rooms) != 0 || players[1].roomID != "" {
		t.Fatal("match survived loading dropout")
	}
}
func TestTierGlobalHandoff(t *testing.T) {
	g := newGlobalLobby(t)
	players := tierPlayers(g.home, 83)
	g.node.wall = g.home.wall
	g.node.tickets.WithClock(g.node.now)
	g.home.clock.Advance(time.Second)
	var id string
	for _, p := range players {
		event := g.raceHost(p)
		id = event["roomId"].(string)
		if id != p.roomID {
			t.Fatal("unassigned")
		}
		_, _, room := g.enterNode(p.name, event["ticket"].(string))
		assertEqual(t, room["tierSeason"], 83)
		assertEqual(t, raceOf(room)["gameplay"], "tierItem")
	}
	g.node.clock.Advance(91 * time.Second)
	list := g.fakes.returned()
	if len(list) != 1 {
		t.Fatal("lost timeout return")
	}
	g.home.lobby.ReturnHome(list[0].HandoffID, list[0].Room, "")
	if players[0].roomID != "" || len(g.home.lobby.rooms) != 0 {
		t.Fatal("home retained room")
	}
}

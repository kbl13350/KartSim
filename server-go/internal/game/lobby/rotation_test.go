package lobby

import (
	"encoding/binary"
	"math"
	"testing"
	"time"

	"kartsim/internal/game/itemmode"
	"kartsim/internal/shared/competition"
)

func specialRoom(t *testing.T, game string, n int) (*harness, []*Client, map[string]any) {
	t.Helper()
	h := newHarness(t)
	m := competition.Special(game)
	h.wall = time.Date(2027, 1, 1, 6, 0, 0, 0, time.UTC)
	h.tickets.WithClock(h.now)
	players := h.connectN(n)
	mode := "individual"
	if m.Team {
		mode = "team"
	}
	req := createRequest(map[string]any{"mode": mode, "gameplay": game, "channelName": m.Channel, "capacity": 8})
	if len(m.Days) > 0 {
		for m.Open(h.wall.UnixMilli()) {
			h.advanceWall(24 * time.Hour)
		}
		assertEqual(t, h.errorCode(players[0], req), "ROTATION_CLOSED")
		for !m.Open(h.wall.UnixMilli()) {
			h.advanceWall(24 * time.Hour)
		}
	}
	return h, players, h.joinAndReady(players, h.command(players[0], req))
}
func launchSpecial(h *harness, players []*Client, snap map[string]any) *room {
	h.t.Helper()
	id := snap["roomId"].(string)
	doc := h.command(players[0], map[string]any{"type": "start", "roomId": id, "revision": snap["revision"]})
	for _, p := range players {
		h.must(p, map[string]any{"type": "loaded", "roomId": id, "raceId": raceOf(doc)["raceId"]})
	}
	h.clock.Advance(countdown)
	r := h.lobby.rooms[id]
	if r.phase != "racing" {
		h.t.Fatal("did not start", r.phase)
	}
	return r
}
func TestRotationModesAndDuoScore(t *testing.T) {
	for _, g := range []string{competition.MiniGround, competition.MiniBoost, competition.DuoSpeed, competition.DuoItem} {
		t.Run(g, func(t *testing.T) {
			h, ps, s := specialRoom(t, g, 8)
			r := launchSpecial(h, ps, s)
			rc := r.race
			if competition.Special(g).Item != (rc.items != nil) {
				t.Fatal("wrong item owner")
			}
			if competition.IsDuo(g) {
				for i, p := range ps {
					assertEqual(t, rc.rosterTeams[p.playerID], i/2+1)
				}
				h.clock.Advance(time.Minute)
				for i, j := range []int{6, 4, 5, 0, 1, 2, 3, 7} {
					h.clock.Advance(1 * time.Second)
					h.must(ps[j], map[string]any{"type": "finish", "roomId": r.id, "raceId": rc.id, "elapsedMs": 61000 + i*1000})
				}
				winner := 3
				if g == competition.DuoItem {
					winner = 4
				}
				assertEqual(t, rc.winningTeam, winner)
				if rc.duoScores == nil || *rc.duoScores != [4]int{9, 5, 15, 11} || rc.results[2].points != 7 {
					t.Fatal(rc.duoScores)
				}
			}
		})
	}
	h, ps, s := specialRoom(t, competition.DuoItem, 5)
	assertEqual(t, h.errorCode(ps[0], map[string]any{"type": "start", "roomId": s["roomId"], "revision": s["revision"]}), "DUO_PAIRS_REQUIRED")
}
func flagMotion(h *harness, p *Client, r *room, pos flagPoint, seq uint32) {
	frame := motionFrame(r.race.id, 0, 0, motionHeaderLength+kinematicPayloadLength(2))
	binary.LittleEndian.PutUint32(frame[4:], seq)
	for j, n := range []float64{pos.X, -pos.Z, pos.Y} {
		binary.LittleEndian.PutUint32(frame[motionHeaderLength+4+j*4:], math.Float32bits(float32(n)))
	}
	h.lobby.RelayMotion(p, frame)
}
func TestFlagTeamOriginalSpawnsAndOvertime(t *testing.T) {
	for _, id := range competition.RotationSchedule.Tracks {
		t.Run(id, func(t *testing.T) {
			h, ps, s := specialRoom(t, competition.FlagTeam, 4)
			s = h.command(ps[0], map[string]any{"type": "track", "roomId": s["roomId"], "trackId": id})
			r := launchSpecial(h, ps, s)
			rc := r.race
			f := rc.flag
			assertEqual(t, rc.trackID, id)
			if f.Starts[0] != arenas[id].Team[0] || len(f.Players) != 4 || rc.items == nil {
				t.Fatal(id)
			}
			assertEqual(t, h.errorCode(ps[0], map[string]any{"type": "finish", "raceId": rc.id, "roomId": r.id, "elapsedMs": 1000}), "FLAG_FINISH_DISABLED")
			h.clock.Advance(flagLimit * time.Millisecond)
			if !f.Overtime || r.phase != "racing" {
				t.Fatal(f.Overtime, r.phase)
			}
			flagMotion(h, ps[0], r, f.Center, 1)
			assertEqual(t, f.Holder, ps[0].playerID)
			flagMotion(h, ps[0], r, f.Goals[0], 1)
			assertEqual(t, f.Scores, [2]int{})
			for i := 1; i <= 12; i++ {
				h.clock.Advance(500 * time.Millisecond)
				a, b := f.Center, f.Goals[0]
				u := float64(i) / 12
				flagMotion(h, ps[0], r, flagPoint{X: a.X + (b.X-a.X)*u, Y: a.Y + (b.Y-a.Y)*u, Z: a.Z + (b.Z-a.Z)*u}, uint32(i+1))
			}
			assertEqual(t, r.phase, "finished")
			assertEqual(t, rc.winningTeam, 1)
			assertEqual(t, f.Scores, [2]int{1, 0})
			assertEqual(t, f.Outcome, "golden")
			if len(h.recorder.settlements()) != 1 {
				t.Fatal("missing result")
			}
			h.clock.Advance(2 * time.Minute)
			if len(h.recorder.settlements()) != 1 {
				t.Fatal("duplicate settlement")
			}
		})
	}
}
func TestRotationFlagHeldTimeAndHit(t *testing.T) {
	h, ps, s := specialRoom(t, competition.FlagIndividual, 3)
	h.lobby.itemTests = true
	r := launchSpecial(h, ps, s)
	rc, f := r.race, r.race.flag
	ir := &itemRace{t: t, h: h, roomID: r.id, raceID: rc.id, sequences: map[*Client]int{}}
	h.clock.Advance(20 * time.Second)
	flagMotion(h, ps[1], r, f.Center, 1)
	flagMotion(h, ps[2], r, f.Center, 1)
	assertEqual(t, f.Holder, ps[1].playerID)
	ir.send(ps[2], "cube", map[string]any{"cubeId": 1, "capacity": 2, "testItemId": itemmode.Rocket})
	ir.send(ps[2], "use", map[string]any{"itemId": itemmode.Rocket, "targetId": ps[1].playerID})
	h.clock.Advance(300 * time.Millisecond)
	for range 2 {
		ir.send(ps[1], "hit", map[string]any{"useId": 1, "itemId": itemmode.Rocket, "result": "hit"})
	}
	assertEqual(t, f.Holder, ps[2].playerID)
	assertEqual(t, f.Players[ps[2].playerID].Steals, 1)
	flagMotion(h, ps[2], r, f.Center, 2)
	h.clock.Advance(4 * time.Second)
	assertEqual(t, f.Holder, "")
	assertEqual(t, f.Players[ps[1].playerID].Held, int64(300))
	assertEqual(t, f.Players[ps[2].playerID].Held, int64(2000))
	h.clock.Advance(4 * time.Minute)
	assertEqual(t, r.phase, "finished")
	assertEqual(t, rc.results[0].playerID, ps[2].playerID)
	assertEqual(t, len(h.recorder.settlements()), 1)
}

func TestRotationDuoRandomPairsAndClosedSeats(t *testing.T) {
	for _, n := range []int{4, 6, 8} {
		h, ps, s := specialRoom(t, competition.DuoItem, n)
		r := h.lobby.rooms[s["roomId"].(string)]
		s = h.command(ps[0], map[string]any{"type": "random-team", "roomId": r.id, "revision": s["revision"], "enabled": true})
		if n < 8 {
			// The host may have closed one of the seats before shuffling.
			m := r.members[1]
			m.slot, m.team = 7, 4
			r.closedSlots = []int{1}
		}
		launchSpecial(h, ps, s)
		pairs := [4]int{}
		occupied := [8]bool{}
		for _, m := range r.members {
			if !validSeat(r, m.slot) || occupied[m.slot] || m.team != m.slot/2+1 || r.race.rosterTeams[m.playerID] != m.team {
				t.Fatal(n, m.slot, m.team)
			}
			occupied[m.slot] = true
			pairs[m.team-1]++
		}
		for i, size := range pairs {
			if i < n/2 && size != 2 || i >= n/2 && size != 0 {
				t.Fatal(n, pairs)
			}
		}
		for _, slot := range r.closedSlots {
			if occupied[slot] {
				t.Fatal(n, "assigned closed seat", slot)
			}
		}
	}
}

func TestFlagDepartureDropsFlagAndEndsOnce(t *testing.T) {
	h, ps, s := specialRoom(t, competition.FlagIndividual, 3)
	r := launchSpecial(h, ps, s)
	h.clock.Advance(15 * time.Second)
	f := r.race.flag
	flagMotion(h, ps[0], r, f.Center, 1)
	assertEqual(t, f.Holder, ps[0].playerID)
	h.clock.Advance(time.Second)
	h.must(ps[0], leaveRequest(r.id))
	assertEqual(t, r.phase, "racing")
	assertEqual(t, f.Holder, "")
	assertEqual(t, f.Players[ps[0].playerID].Held, int64(1000))
	h.clock.Advance(2 * time.Second)
	flagMotion(h, ps[2], r, f.Center, 1)
	assertEqual(t, f.Holder, ps[2].playerID)
	h.must(ps[1], leaveRequest(r.id))
	assertEqual(t, r.phase, "finished")
	assertEqual(t, f.Outcome, "left")
	assertEqual(t, r.race.results[0].playerID, ps[2].playerID)
	for _, row := range r.race.results[1:] {
		if row.elapsedMs != nil {
			t.Fatal("leaver received race credit", row)
		}
	}
	h.clock.Advance(time.Minute * 6)
	assertEqual(t, len(h.recorder.settlements()), 1)
}

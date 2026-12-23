package lobby

import (
	"net/http"

	"kartsim/internal/shared/competition"
)

func rotationClosed() error { return fail(http.StatusConflict, "ROTATION_CLOSED") }
func circuitItem(g string) bool {
	return g == "item" || competition.IsSpecialItem(g) && !competition.IsFlag(g)
}
func teamCount(r *room) int {
	if competition.IsDuo(r.gameplay) {
		return r.capacity / 2
	}
	return 2
}
func validSeat(r *room, slot int) bool {
	if r.mode != "team" || competition.IsDuo(r.gameplay) {
		return slot >= 0 && slot < r.capacity
	}
	return slot >= 0 && slot < 8 && slot%4 < r.capacity/2
}
func seatRange(r *room, team int) (int, int) {
	if r.mode != "team" {
		return 0, r.capacity
	}
	if team < 1 || team > teamCount(r) {
		return 0, 0
	}
	if competition.IsDuo(r.gameplay) {
		return 2 * (team - 1), 2
	}
	return 4 * (team - 1), r.capacity / 2
}

// Fill a pair before opening the next one, so four riders can start even
// in an eight-seat room. Riders can move to other pairs before readying.
func preferredDuo(r *room) int {
	first := 0
	for i := 1; i <= teamCount(r); i++ {
		if availableSlot(r, i) < 0 {
			continue
		}
		if first == 0 {
			first = i
		}
		for _, m := range r.members {
			if m.team == i {
				return i
			}
		}
	}
	return first
}
func duoCanStart(r *room) bool {
	if !competition.IsDuo(r.gameplay) {
		return true
	}
	if len(r.members) < 4 || len(r.members)%2 != 0 {
		return false
	}
	if r.randomTeam {
		return true
	}
	var n [4]int
	for _, m := range r.members {
		if m.team < 1 || m.team > teamCount(r) || m.team != m.slot/2+1 {
			return false
		}
		n[m.team-1]++
	}
	for _, size := range n {
		if size != 0 && size != 2 {
			return false
		}
	}
	return true
}
func duoRosterPresent(r *room) bool { return len(racers(r)) == len(r.race.rosterIDs) }
func scoreDuo(rc *race) {
	var scores [4]int
	for i := range rc.results {
		row := &rc.results[i]
		if row.elapsedMs != nil && row.rank > 0 && row.rank < len(competition.RotationSchedule.DuoPoints) {
			row.points = competition.RotationSchedule.DuoPoints[row.rank]
		}
		if team := rc.rosterTeams[row.playerID]; team >= 1 && team <= 4 {
			scores[team-1] += row.points
		}
	}
	rc.duoScores = &scores
	// Ties in a speed race go to the team of the earlier finisher. Item
	// races are always decided by the first finisher, regardless of points.
	for _, row := range rc.results {
		team := rc.rosterTeams[row.playerID]
		if team < 1 || team > 4 {
			continue
		}
		if rc.winningTeam == 0 || scores[team-1] > scores[rc.winningTeam-1] {
			rc.winningTeam = team
		}
		if rc.gameplay == competition.DuoItem {
			break
		}
	}
}

package lobby

import (
	"time"

	"kartsim/internal/shared/competition"
)

const soloRoomTimeout = 10 * time.Minute

func (r *room) waitingAlone() bool {
	return len(r.members) == 1 && !r.gaming() && r.handoffID == "" && !competition.IsTier(r.gameplay)
}

// Creation and handoff don't broadcast. All other membership and race changes
// go through broadcastRoom. Editing settings never extends a continuous wait.
func (l *Lobby) updateSoloWait(r *room) {
	if !r.waitingAlone() {
		delete(l.soloDeadlines, r.id)
		return
	}
	if _, waiting := l.soloDeadlines[r.id]; waiting {
		return
	}
	deadline := l.clock.Now() + soloRoomTimeout.Milliseconds()
	// Joining and leaving repeatedly must not accumulate ten-minute callbacks.
	// The existing timer always fires at or before any newly added deadline.
	if l.soloDeadlines == nil {
		l.soloDeadlines = make(map[string]int64)
		l.schedule(soloRoomTimeout, l.expireSoloRooms)
	}
	l.soloDeadlines[r.id] = deadline
}

func (l *Lobby) expireSoloRooms() {
	now := l.clock.Now()
	var next int64
	for id, deadline := range l.soloDeadlines {
		if deadline > now {
			if next == 0 || deadline < next {
				next = deadline
			}
			continue
		}
		delete(l.soloDeadlines, id)
		r := l.rooms[id]
		if r == nil || !r.waitingAlone() {
			continue
		}
		if c := l.clients[r.members[0].playerID]; c != nil && c.roomID == id {
			l.leaveInternal(c, r)
			c.emit(encode(obj{{"type", "left"}, {"roomId", id}, {"code", "ROOM_IDLE_TIMEOUT"}}))
		} else {
			l.removeRoom(r)
		}
	}
	if next == 0 {
		l.soloDeadlines = nil
		return
	}
	l.schedule(time.Duration(max(0, next-l.clock.Now()))*time.Millisecond, l.expireSoloRooms)
}

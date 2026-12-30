package lobby

import (
	"net/http"
	"time"
)

// InviteToRoom checks a live member's room under the lobby lock. queue must
// only enqueue the push, never perform network or database I/O. No seat is
// reserved and no password is disclosed.
func (l *Lobby) InviteToRoom(roomID, from, to string, queue func(name, gameplay string, locked bool, expiresAt int64) error) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	r := l.rooms[roomID]
	if l.closed || r == nil || from == "" || to == "" {
		return fail(http.StatusNotFound, "ROOM_NOT_FOUND")
	}
	sender := r.memberByAccount(from)
	if sender == nil {
		return fail(http.StatusNotFound, "ROOM_NOT_FOUND")
	}
	if r.memberByAccount(to) != nil {
		return fail(http.StatusConflict, "ALREADY_IN_ROOM")
	}
	if err := l.allowDirectJoin(r); err != nil {
		return err
	}
	if r.phase != "open" {
		return errRoomRacing()
	}
	if _, slot := r.joinSeat(); slot < 0 {
		return fail(http.StatusBadRequest, "ROOM_FULL")
	}
	now := l.wall().UnixMilli()
	expiresAt := now + time.Minute.Milliseconds()
	if err := queue(r.name, r.gameplay, r.password != "", expiresAt); err != nil {
		return err
	}
	if sender.invites == nil {
		sender.invites = make(map[string]int64)
	}
	for id, expiry := range sender.invites {
		if expiry <= now {
			delete(sender.invites, id)
		}
	}
	sender.invites[to] = expiresAt
	return nil
}

func (r *room) memberByAccount(id string) *member {
	for _, m := range r.members {
		if m.accountID == id {
			return m
		}
	}
	return nil
}

// The lobby lock is held. Rechecked after the equipment ownership lookup.
func (l *Lobby) hasRoomInvite(roomID, from, to string) bool {
	r := l.rooms[roomID]
	if r == nil {
		return false
	}
	sender := r.memberByAccount(from)
	if sender == nil {
		return false
	}
	expiresAt, ok := sender.invites[to]
	return ok && expiresAt > l.wall().UnixMilli()
}

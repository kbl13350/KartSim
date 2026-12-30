package lobby

import (
	"errors"
	"testing"
	"time"
)

func TestRoomInviteTracksMembership(t *testing.T) {
	h := newHarness(t)
	host, sender, target := h.connectAccount("Host", "host"), h.connectAccount("Sender", "from"), h.connectAccount("Target", "to")
	roomID := h.command(host, createRequest(map[string]any{"capacity": 4}))["roomId"].(string)
	ordinary := map[string]any{"type": "join", "roomId": roomID}
	join := map[string]any{"type": "join", "roomId": roomID, "invitedBy": "from"}
	h.command(sender, ordinary)
	delivered := 0
	invite := func() error {
		return h.lobby.InviteToRoom(roomID, "from", "to", func(_, _ string, locked bool, expiry int64) error {
			delivered++
			if locked || expiry != h.now().Add(time.Minute).UnixMilli() {
				t.Fatal("unexpected invite")
			}
			return nil
		})
	}
	if err := invite(); err != nil {
		t.Fatal(err)
	}
	assertEqual(t, h.errorCode(h.connectAccount("Stranger", "other"), join), "INVITE_EXPIRED")
	// An invitation issued by a non-host expires when they leave, even
	// if they immediately come back to the same room.
	h.must(sender, leaveRequest(roomID))
	assertEqual(t, codeOf(t, invite()), "ROOM_NOT_FOUND")
	h.command(sender, ordinary)
	assertEqual(t, h.errorCode(target, join), "INVITE_EXPIRED")
	refused := errors.New("not delivered")
	if err := h.lobby.InviteToRoom(roomID, "from", "to", func(string, string, bool, int64) error { return refused }); err != refused {
		t.Fatal(err)
	}
	assertEqual(t, h.errorCode(target, join), "INVITE_EXPIRED")
	if err := invite(); err != nil {
		t.Fatal(err)
	}
	// It is still possible for a seat to close or a race to start after
	// the invitation was queued. Joining must use the current room state.
	r := h.lobby.rooms[roomID]
	r.away = &awayRoom{}
	assertEqual(t, h.errorCode(target, join), "ROOM_RACING")
	r.away = nil
	r.closedSlots = []int{2, 3}
	assertEqual(t, h.errorCode(target, join), "ROOM_FULL")
	r.closedSlots = nil
	h.command(target, join)
	h.must(target, leaveRequest(roomID))
	h.command(target, ordinary)
	assertEqual(t, delivered, 2)
}

func TestRoomInviteChecksAvailability(t *testing.T) {
	h := newHarness(t)
	host := h.connectAccount("Host", "host")
	roomID := h.command(host, createRequest(map[string]any{"capacity": 2}))["roomId"].(string)
	r := h.lobby.rooms[roomID]
	check := func(want string) {
		t.Helper()
		err := h.lobby.InviteToRoom(roomID, "host", "to", func(string, string, bool, int64) error {
			t.Fatal("cannot deliver")
			return nil
		})
		assertEqual(t, codeOf(t, err), want)
	}
	r.closedSlots = []int{1}
	check("ROOM_FULL")
	r.closedSlots = nil
	r.away = &awayRoom{}
	check("ROOM_RACING")
	r.away = nil
	r.gameplay = "tierSpeed"
	check("TIER_MATCH_ONLY")
}

func TestRoomInviteRechecksAfterOwnership(t *testing.T) {
	h := newHarness(t)
	ownership := withOwnership(h)
	host, target := h.connectAccount("Host", "host"), h.connectAccount("Target", "to")
	roomID := h.command(host, createRequest(nil))["roomId"].(string)
	if err := h.lobby.InviteToRoom(roomID, "host", "to", func(string, string, bool, int64) error { return nil }); err != nil {
		t.Fatal(err)
	}
	ownership.block, ownership.entered = make(chan struct{}), make(chan struct{})
	result := make(chan error, 1)
	go func() {
		_, err := h.raw(target, map[string]any{"type": "join", "roomId": roomID, "invitedBy": "host", "equipment": gear(123)})
		result <- err
	}()
	select {
	case <-ownership.entered:
	case err := <-result:
		t.Fatalf("expected gear check, got %v", err)
	case <-time.After(3 * time.Second):
		t.Fatal("gear check timeout")
	}
	h.advanceWall(time.Minute)
	close(ownership.block)
	assertEqual(t, codeOf(t, <-result), "INVITE_EXPIRED")
	assertEqual(t, target.roomID, "")
}

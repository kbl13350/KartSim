package api

import (
	"net/http"
	"testing"
	"time"
)

// A locked room invite flows from the sender's HTTP session to each of the
// target's messenger sockets, then back to the existing lobby join command.
func TestMessengerRoomInvite(t *testing.T) {
	clock := newFakeClock(time.Now())
	h := newHarness(t, harnessOptions{mysql: true, now: clock.now})
	idA, nickA, tokenA := h.messengerUser()
	idB, nickB, tokenB := h.messengerUser()
	idC, nickC, tokenC := h.messengerUser()
	alice := h.lobbyPlayerFor(tokenA)
	room := alice.request(map[string]any{"type": "create", "name": "好友一起跑", "capacity": 2,
		"channelName": "speedIndiCombine", "mode": "individual", "speed": 7, "speedVersion": "国服",
		"equipment": starterGear(), "password": "1234"})["room"].(map[string]any)
	roomID := room["roomId"].(string)
	const endpoint = "/api/messenger/room-invite"
	invite := func(token, target, room string) response {
		return h.post(endpoint, map[string]string{"accountId": target, "roomId": room}, bearerHeader(token))
	}
	h.post(endpoint, nil, nil).expect(t, http.StatusUnauthorized, "LOGIN_REQUIRED")
	invite(tokenA, idA, roomID).expect(t, 400, "INVALID_ACCOUNT_ID")
	invite(tokenA, idB, roomID).expect(t, 403, "NOT_FRIENDS")
	h.befriend(tokenA, idA, nickB, tokenB)
	h.befriend(tokenA, idA, nickC, tokenC)
	invite(tokenA, idB, roomID).expect(t, 409, "FRIEND_OFFLINE")
	bob := h.lobbyPlayerFor(tokenB)
	// A lobby connection alone cannot accept a messenger invitation.
	invite(tokenA, idB, roomID).expect(t, 409, "FRIEND_OFFLINE")
	b, _ := h.openMessenger(tokenB)
	settings := func(invisible, blocked bool) {
		h.put("/api/messenger/settings", map[string]bool{"blockFriendRequests": false, "blockGameInvites": blocked,
			"invisible": invisible}, bearerHeader(tokenB)).expect(t, 200, "")
		b.expect("sync")
	}
	settings(true, false)
	invite(tokenA, idB, roomID).expect(t, 409, "FRIEND_OFFLINE")
	settings(false, true)
	invite(tokenA, idB, roomID).expect(t, 403, "GAME_INVITES_BLOCKED")
	settings(false, false)
	invite(tokenB, idA, roomID).expect(t, 404, "ROOM_NOT_FOUND")
	invite(tokenA, idB, newUUID()).expect(t, 404, "ROOM_NOT_FOUND")
	join := func(from, password string) map[string]any {
		return bob.request(map[string]any{"type": "join", "roomId": roomID, "password": password, "invitedBy": from, "equipment": starterGear()})
	}
	if m := join(idA, "1234"); m["code"] != "INVITE_EXPIRED" {
		t.Fatalf("unsolicited %v", m)
	}
	second, _ := h.openMessenger(tokenB)
	var result map[string]bool
	invite(tokenA, idB, roomID).expect(t, 200, "").json(t, &result)
	if !result["ok"] {
		t.Fatal(result)
	}
	invite(tokenA, idB, roomID).expect(t, 429, "TOO_MANY_ATTEMPTS")
	for _, client := range []*socket{b, second} {
		msg := client.expect("room-invite")
		if len(msg) != 8 || msg["from"] != idA || msg["nickname"] != nickA || msg["roomId"] != roomID ||
			msg["roomName"] != "好友一起跑" || msg["locked"] != true || msg["gameplay"] != "ordinary" ||
			msg["expiresAt"] != float64(clock.millis()+60_000) {
			t.Fatalf("invite %v", msg)
		}
		client.roundTrip()
	}
	if m := join(idC, "1234"); m["code"] != "INVITE_EXPIRED" {
		t.Fatalf("wrong inviter %v", m)
	}
	if m := join(idA, ""); m["code"] != "INVALID_PASSWORD" {
		t.Fatalf("missing password %v", m)
	}
	if m := join(idA, "1234"); m["type"] != "room" {
		t.Fatalf("join %v", m)
	}
	invite(tokenA, idB, roomID).expect(t, 409, "ALREADY_IN_ROOM")
	invite(tokenA, idC, roomID).expect(t, 400, "ROOM_FULL")
	bob.request(map[string]any{"type": "leave", "roomId": roomID})
	if m := join(idA, "1234"); m["code"] != "INVITE_EXPIRED" {
		t.Fatalf("reused invite %v", m)
	}
	clock.advance(10 * time.Second)
	invite(tokenA, idB, roomID).expect(t, 200, "")
	b.expect("room-invite")
	clock.advance(time.Minute)
	if m := join(idA, "1234"); m["code"] != "INVITE_EXPIRED" {
		t.Fatalf("stale invite %v", m)
	}
	h.post("/api/messenger/blocks/add", map[string]string{"accountId": idA}, bearerHeader(tokenB)).expect(t, 200, "")
	invite(tokenA, idB, roomID).expect(t, 403, "NOT_FRIENDS")
}

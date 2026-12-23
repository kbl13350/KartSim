package api

import (
	"github.com/gorilla/websocket"
	"kartsim/internal/data/datatest"
	"kartsim/internal/data/myroom"
	"kartsim/internal/data/store"
	"strings"
	"testing"
)

func TestCoupleRoomLetterAndDiscard(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true})
	const path = "/api/myroom/couple"
	h.get(path, nil).expect(t, 401, "LOGIN_REQUIRED")
	a, name, token := h.messengerUser()
	b, _, other := h.messengerUser()
	from, to := bearerHeader(token), bearerHeader(other)
	ask := map[string]any{"action": "send", "accountId": b, "message": " hello\r\nworld "}
	h.post(path, ask, from).expect(t, 409, "COUPLE_ROOM_REQUIRED")
	enter := func(token, owner string) *socket {
		ws, _, err := websocket.DefaultDialer.Dial("ws"+strings.TrimPrefix(h.public.URL, "http")+"/api/myroom/ws", nil)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { ws.Close() })
		s := &socket{t: t, ws: ws}
		s.send(map[string]any{"type": "hello", "token": token})
		s.expect("welcome")
		s.send(map[string]any{"type": "enter", "requestId": "1", "nickname": owner})
		s.expect("room")
		return s
	}
	one, two := enter(token, ""), enter(other, name)
	one.expect("joined")
	h.post(path, ask, from).expect(t, 409, "ITEM_NOT_ENOUGH")
	datatest.Exec(t, h.db, "INSERT INTO inventory_items(account_id,category,item_id,system_key,quantity,expires_at,source,created_at,updated_at) VALUES(?,23,4,'',1,NULL,'test',0,0)", a)
	h.post(path, ask, from).expect(t, 200, "")
	letter := two.expect("couple")
	var now struct {
		Partner  *store.Partner
		Proposal *myroom.Proposal
	}
	h.get(path, to).expect(t, 200, "").json(t, &now)
	p := now.Proposal
	if p == nil || p.Peer.ID != a || p.Message != "hello world" || p.Out || float64(p.ID) != letter["id"] || letter["event"] != "letter" {
		t.Fatal(p, letter)
	}
	accept := map[string]any{"action": "accept", "id": p.ID}
	h.post(path, accept, from).expect(t, 409, "COUPLE_GONE")
	h.post(path, accept, to).expect(t, 200, "").json(t, &now)
	if now.Partner == nil || now.Partner.ID != a || now.Proposal != nil {
		t.Fatal(now)
	}
	if one.expect("couple")["event"] != "accepted" || two.expect("couple")["event"] != "accepted" {
		t.Fatal("missing result")
	}
	h.post(path, accept, to).expect(t, 409, "COUPLE_GONE")
	h.post(path, map[string]any{"action": "break", "accountId": a, "since": now.Partner.Since}, to).expect(t, 200, "")
	if one.expect("couple")["event"] != "broken" {
		t.Fatal("missing breakup")
	}
	h.get(path, from).expect(t, 200, "").json(t, &now)
	if now.Partner != nil {
		t.Fatal(now.Partner)
	}
}

package myroom

import (
	"testing"
	"time"
)

func TestCoupleInRoomAndSession(t *testing.T) {
	h := newTestHub(t)
	a, b := h.connect("a"), h.connect("b")
	a.enter(nil)
	a.expect("room")
	keyA, keyB := "key-token-a", "key-token-b"
	send := func() error { return h.hub.SendLetter("a", keyA, "b", "hello") }
	if send() == nil {
		t.Fatal("different rooms")
	}
	b.enter(map[string]any{"nickname": "Na"})
	b.expect("room")
	a.expect("joined")
	if send() != nil || send() == nil {
		t.Fatal("exclusive")
	}
	b.expect("couple")
	peers, p := h.hub.Letters("b", keyB)
	if p == nil || p.Out || p.Peer.ID != "a" || p.Message != "hello" || len(peers) != 1 {
		t.Fatal(p, peers)
	}
	if err := h.hub.AnswerLetter("a", keyA, p.ID, "accept", nil); err == nil {
		t.Fatal("sender accepted")
	}
	if err := h.hub.AnswerLetter("b", "other", p.ID, "accept", nil); err == nil {
		t.Fatal("other login")
	}
	if err := h.hub.AnswerLetter("b", keyB, p.ID, "decline", nil); err != nil {
		t.Fatal(err)
	}
	if send() == nil {
		t.Fatal("ignored decline")
	}
	if a.expect("couple")["event"] != "declined" {
		t.Fatal("missing decline")
	}
	b.expect("couple")
	if h.hub.SendLetter("b", keyB, "a", "hi") != nil {
		t.Fatal("reverse")
	}
	a.expect("couple")
	_, p = h.hub.Letters("b", keyB)
	h.advance(91 * time.Second)
	if h.hub.AnswerLetter("a", keyA, p.ID, "accept", nil) == nil {
		t.Fatal("expired")
	}
	if a.expect("couple")["event"] != "expired" {
		t.Fatal("no timeout")
	}
	b.expect("couple")
	if h.hub.SendLetter("b", keyB, "a", "hi") != nil {
		t.Fatal("retry")
	}
	a.expect("couple")
	_, p = h.hub.Letters("a", keyA)
	count := 0
	if err := h.hub.AnswerLetter("a", keyA, p.ID, "accept", func(from, to string) error {
		count++
		if from != "b" || to != "a" {
			t.Fatal(from, to)
		}
		_, view := h.hub.Letters("b", keyB)
		if view == nil || view.Peer.ID != "a" {
			t.Fatal(view)
		}
		return nil
	}); err != nil || count != 1 {
		t.Fatal(err, count)
	}
	if a.expect("couple")["event"] != "accepted" || b.expect("couple")["event"] != "accepted" {
		t.Fatal("missing result")
	}
	if h.hub.AnswerLetter("a", keyA, p.ID, "accept", nil) == nil {
		t.Fatal("duplicate")
	}
	if h.hub.SendLetter("b", keyB, "a", "hi") != nil {
		t.Fatal("retry")
	}
	a.expect("couple")
	b.ws.Close()
	if a.expect("couple")["event"] != "cancelled" {
		t.Fatal("missing cancellation")
	}
	a.expect("left")
	if _, p = h.hub.Letters("a", keyA); p != nil {
		t.Fatal("orphan", p)
	}
}

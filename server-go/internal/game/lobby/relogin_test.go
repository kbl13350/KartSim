package lobby

import (
	"context"
	"net/http"
	"testing"

	"kartsim/internal/shared/apierr"
	"kartsim/internal/shared/contract"
	"kartsim/internal/shared/ticket"
)

// Re-entry is allowed only after all checks pass, and only for the same
// signed account. Moving the host out of a room leaves the other seat live.
func TestLobbyReentryReplacesOnlyTheClaimedAccount(t *testing.T) {
	h := newHarness(t)
	var claimErr error
	h.lobby.claimAccount = func(ctx context.Context, req contract.PresenceClaimRequest, nonce string) (func(), error) {
		if nonce == "" || req.AccountID == "" {
			t.Fatal("replacement without account ticket")
		}
		return func() {}, claimErr
	}
	sink := &closingSink{}
	old := NewClient(sink)
	signIn := func() map[string]any { return accountHello(h, "Host", "a", gear(387)) }
	h.must(old, signIn())
	other := h.connectAccount("Other", "b")
	roomID := h.command(old, createRequest(nil))["roomId"].(string)
	h.command(other, map[string]any{"type": "join", "roomId": roomID})
	assertEqual(t, h.errorCode(h.newClient(), helloRequest("host", h.guestTicket())), "NICKNAME_TAKEN")
	assertEqual(t, h.errorCode(h.newClient(), accountHello(h, "HOST", "c", equipment())), "NICKNAME_TAKEN")
	o := withOwnership(h)
	o.set([]int{387}, nil)
	assertEqual(t, h.errorCode(h.newClient(), signIn()), "ITEM_NOT_OWNED")
	o.set(nil, nil)
	claimErr = apierr.New(http.StatusUnauthorized, "SESSION_REPLACED")
	assertEqual(t, h.errorCode(h.newClient(), signIn()), "SESSION_REPLACED")
	if !h.lobby.Admitted(old) || len(sink.closes) != 0 || !h.lobby.Admitted(other) {
		t.Fatal("failed or unrelated hello evicted a player")
	}

	claimErr = nil
	h.lobby.maxPlayers = 2
	assertEqual(t, h.errorCode(h.newClient(), accountHello(h, "Third", "c", equipment())), "SERVER_FULL")
	current := h.newClient()
	h.must(current, signIn())
	assertEqual(t, sink.closes, []string{"1008 nickname taken elsewhere"})
	assertEqual(t, h.errorCode(old, createRequest(nil)), "SESSION_REPLACED")
	h.lobby.Disconnect(old)
	assertEqual(t, len(h.presence.releases), 1)
	assertEqual(t, h.presence.releases[0].PlayerID, old.playerID)
	r := h.lobby.rooms[roomID]
	if !h.lobby.Admitted(current) || h.lobby.Admitted(old) || current.roomID != "" ||
		r == nil || len(r.members) != 1 || r.hostID != other.playerID {
		t.Fatal("replacement kept the old seat, moved the new login into it or lost the other player")
	}
}

func TestReloginWhileOldRoomCommandIsCheckingGear(t *testing.T) {
	h := newHarness(t)
	o := withOwnership(h)
	old := h.connectAccount("Racer", "a")
	o.block, o.entered = make(chan struct{}), make(chan struct{})
	done := make(chan error, 1)
	go func() {
		_, err := h.raw(old, createRequest(map[string]any{"equipment": gear(387)}))
		done <- err
	}()
	<-o.entered
	replaced := h.lobby.ReplaceAccount("a")
	close(o.block)
	assertEqual(t, codeOf(t, <-done), "SESSION_REPLACED")
	if !replaced || len(h.lobby.rooms) != 0 || h.lobby.Admitted(old) {
		t.Fatal("a delayed command created a room after logout")
	}
}

func TestNewLobbyPlayerReplacesOldCitySocketBeforeHeartbeat(t *testing.T) {
	g := newGlobalLobby(t)
	h := g.node
	entry := func(id string) map[string]any {
		return helloRequest("ignored", h.sign(ticket.Claims{AccountID: "a", Nickname: "Racer",
			Use: ticket.UseCity, PlayerID: id}))
	}
	sink := &closingSink{}
	old := NewClient(sink)
	h.must(old, entry("first"))
	h.lobby.maxPlayers = 1
	g.fakes.currentPlayer = "second"
	current := h.newClient()
	h.must(current, entry("second"))
	assertEqual(t, sink.closes, []string{"1008 nickname taken elsewhere"})
	if _, ok := h.lobby.Profile(old); ok {
		t.Fatal("old connection still has a city profile")
	}
	// A delayed ticket with the previous player ID cannot take it back.
	assertEqual(t, h.errorCode(h.newClient(), entry("first")), "SESSION_REPLACED")
	assertEqual(t, h.errorCode(h.newClient(), entry("second")), "ACCOUNT_ONLINE")
	h.lobby.Disconnect(old)
	if !h.lobby.Admitted(current) || len(h.presence.claims) != 0 || len(h.presence.releases) != 0 {
		t.Fatal("node changed the lobby's reservations")
	}
}

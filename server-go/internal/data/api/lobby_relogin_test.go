package api

import (
	"net/http"
	"sync"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"kartsim/internal/data/datatest"
	"kartsim/internal/shared/contract"
)

// The harness does not run the lobby heartbeat. Login itself must release
// the old seat, even if the new device has not opened a socket yet.
func TestGlobalLobbyRelogin(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true})
	name := "login" + datatest.Unique()
	id, first := h.register(name, name)
	old := h.lobbyPlayerFor(first)
	h.api.lobby.heartbeat(t.Context())

	h.post("/multiplayer/auth/login", map[string]string{"username": name, "password": "wrong-password"}, nil).
		expect(t, http.StatusUnauthorized, "INVALID_CREDENTIALS")
	room := old.request(map[string]any{"type": "create", "name": "重登", "capacity": 4,
		"channelName": "speedIndiCombine", "mode": "individual", "speed": 7, "speedVersion": "国服",
		"equipment": starterGear()})
	if room["type"] != "room" {
		t.Fatalf("failed login disturbed the existing player: %v", room)
	}

	second := h.login(name, password)
	if players, rooms := h.api.lobby.lobby.Counts(); players != 0 || rooms != 0 {
		t.Fatalf("login left %d players and %d rooms before the next hello", players, rooms)
	}
	current := h.reenterLobby(second)
	h.checkLobbyReplacement(id, old, current)
	h.get("/api/account", bearerHeader(first)).expect(t, http.StatusUnauthorized, "SESSION_REPLACED")
}

// A browser refresh reuses the active login and requests a new ticket.
func TestGlobalLobbyRefresh(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true})
	name := "tab" + datatest.Unique()
	id, token := h.register(name, name)
	old := h.lobbyPlayerFor(token)
	h.api.lobby.heartbeat(t.Context())
	delayed := h.issueLobbyTicket(token)
	current := h.reenterLobby(token)
	h.checkLobbyReplacement(id, old, current)
	h.rejectDelayedTicket(delayed, current)
	h.get("/api/account", bearerHeader(token)).expect(t, http.StatusOK, "")
}

func TestGlobalLobbyRejectsTicketFromReplacedLogin(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true})
	name := "late" + datatest.Unique()
	_, first := h.register(name, name)
	h.claimStarter(first, 2, 6, 4)
	delayed := h.issueLobbyTicket(first)
	current := h.reenterLobby(h.login(name, password))
	h.api.lobby.heartbeat(t.Context())
	h.rejectDelayedTicket(delayed, current)
}

// Racing password logins must leave exactly one usable session, even if
// their HTTP responses arrive in the opposite order.
func TestGlobalLobbyConcurrentLogins(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true})
	name := "same" + datatest.Unique()
	id, first := h.register(name, name)
	old := h.lobbyPlayerFor(first)
	h.api.lobby.heartbeat(t.Context())
	var replies [2]response
	var wg sync.WaitGroup
	for i := range replies {
		wg.Go(func() {
			replies[i] = h.post("/multiplayer/auth/login", map[string]string{"username": name, "password": password}, nil)
		})
	}
	wg.Wait()
	var active string
	for _, reply := range replies {
		var login struct{ Token string }
		reply.expect(t, http.StatusOK, "").json(t, &login)
		status := h.get("/api/account", bearerHeader(login.Token))
		if status.status == http.StatusOK {
			if active != "" {
				t.Fatal("both new sessions survived")
			}
			active = login.Token
		} else {
			status.expect(t, http.StatusUnauthorized, "SESSION_REPLACED")
		}
	}
	if active == "" {
		t.Fatal("both new sessions were revoked")
	}
	h.checkLobbyReplacement(id, old, h.reenterLobby(active))
}

func (h *harness) checkLobbyReplacement(accountID string, old, current *lobbyPlayer) {
	h.t.Helper()
	// Even before the next heartbeat, a game node must see the new owner.
	check := contract.LobbyPlayerCheckRequest{NodeID: "game-a", AccountID: accountID, PlayerID: old.id}
	h.call(contract.PathLobbyPlayerCheck, check).expect(h.t, http.StatusUnauthorized, "SESSION_REPLACED")
	check.PlayerID = current.id
	h.call(contract.PathLobbyPlayerCheck, check).expect(h.t, http.StatusOK, "")

	_ = old.conn.SetReadDeadline(time.Now().Add(2 * time.Second))
	for {
		_, _, err := old.conn.ReadMessage()
		if err != nil {
			if !websocket.IsCloseError(err, websocket.ClosePolicyViolation) {
				h.t.Fatalf("old lobby connection: %v", err)
			}
			break
		}
	}
	h.api.lobby.heartbeat(h.t.Context())
	players, rooms := h.api.lobby.lobby.Online()
	if len(players) != 1 || players[0].PlayerID != current.id || current.id == old.id || rooms != 0 {
		h.t.Fatalf("expected only the new player %q, got %+v and %d rooms", current.id, players, rooms)
	}
	if reply := current.request(map[string]any{"type": "clock", "clientTick": 1}); reply["type"] != "clock" {
		h.t.Fatalf("new lobby connection: %v", reply)
	}
}

func (h *harness) rejectDelayedTicket(ticket string, current *lobbyPlayer) {
	h.t.Helper()
	_, reply := h.enterWithTicket(ticket)
	if reply["type"] != "error" || reply["code"] != "SESSION_REPLACED" {
		h.t.Fatalf("late hello with an older unused ticket: %v", reply)
	}
	if reply := current.request(map[string]any{"type": "clock", "clientTick": 1}); reply["type"] != "clock" {
		h.t.Fatalf("late ticket disturbed the new player: %v", reply)
	}
}

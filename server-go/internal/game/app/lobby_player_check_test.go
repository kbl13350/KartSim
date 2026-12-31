package app

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gorilla/websocket"

	"kartsim/internal/game/config"
	"kartsim/internal/game/lobby"
	"kartsim/internal/shared/apierr"
	"kartsim/internal/shared/contract"
	"kartsim/internal/shared/ticket"
)

func TestRaceHostCheckLobbyPlayer(t *testing.T) {
	fake := newFakeData()
	data := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != contract.PathLobbyPlayerCheck {
			fake.ServeHTTP(w, r)
			return
		}
		var req contract.LobbyPlayerCheckRequest
		if r.Method != http.MethodPost || r.Header.Get(contract.ClusterKeyHeader) != e2eSecret ||
			json.NewDecoder(r.Body).Decode(&req) != nil ||
			req.NodeID != e2eNode || req.AccountID != "acct" {
			t.Errorf("unexpected player check %s %s %+v", r.Method, r.URL.Path, req)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		switch req.PlayerID {
		case "current":
			apierr.WriteJSON(w, http.StatusOK, contract.OK{OK: true})
		case "previous":
			apierr.WriteError(w, apierr.New(http.StatusUnauthorized, "SESSION_REPLACED"))
		case "unconfirmed":
			apierr.WriteJSON(w, http.StatusOK, contract.OK{})
		default:
			w.WriteHeader(http.StatusBadGateway)
		}
	}))
	t.Cleanup(data.Close)
	n := startNodeWith(t, data.URL, fake, func(cfg *config.Config) {
		cfg.City = true
		cfg.HeartbeatInterval = time.Hour // no periodic eviction during the test
	})
	entry := func(id string) map[string]any {
		return hello("Racer", sign(t, ticket.Claims{Nickname: "Racer", AccountID: "acct",
			PlayerID: id, Use: ticket.UseCity}))
	}
	old := dial(t, n.wsURL, nil)
	if got := old.request(entry("previous")); got["type"] != "welcome" {
		t.Fatal(got)
	}
	if got := old.request(map[string]any{"type": "city-join"}); got["type"] != "city" {
		t.Fatal(got)
	}
	delayed := entry("previous")
	next := dial(t, n.wsURL, nil)
	for _, id := range []string{"offline", "unconfirmed"} {
		if got := next.request(entry(id)); got["code"] != "DATA_SERVICE_UNAVAILABLE" {
			t.Fatalf("unverified replacement %s: %v", id, got)
		}
	}
	if got := next.request(entry("current")); got["type"] != "welcome" || got["playerId"] != "current" {
		t.Fatal(got)
	}
	if _, err := old.read(); !websocket.IsCloseError(err, lobby.ConflictCloseCode) {
		t.Fatalf("previous city connection: %v", err)
	}
	if got := dial(t, n.wsURL, nil).request(delayed); got["code"] != "SESSION_REPLACED" {
		t.Fatalf("delayed city ticket: %v", got)
	}
	if got := next.request(map[string]any{"type": "city-join"}); got["type"] != "city" {
		t.Fatal(got)
	}
}

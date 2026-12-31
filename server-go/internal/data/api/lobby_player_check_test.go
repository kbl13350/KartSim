package api

import (
	"net/http"
	"testing"
	"time"

	"kartsim/internal/data/cache"
	"kartsim/internal/shared/contract"
)

func TestLobbyPlayerCheck(t *testing.T) {
	h := newHarness(t, harnessOptions{})
	const path = contract.PathLobbyPlayerCheck
	req := contract.LobbyPlayerCheckRequest{NodeID: "game-a", PlayerID: "p1", AccountID: "acct"}
	send(t, http.MethodPost, h.internal.URL+path, req, nil).expect(t, http.StatusUnauthorized, "CLUSTER_KEY_INVALID")
	invalid := req
	invalid.NodeID = contract.LobbyNodeID
	h.call(path, invalid).expect(t, http.StatusBadRequest, "INVALID_NODE_ID")
	invalid = req
	invalid.AccountID = ""
	h.call(path, invalid).expect(t, http.StatusBadRequest, "INVALID_ACCOUNT_ID")
	invalid = req
	invalid.PlayerID = ""
	h.call(path, invalid).expect(t, http.StatusBadRequest, "INVALID_PLAYER_ID")

	// A node's own presence, even for the same IDs, is not a lobby seat.
	h.call(path, req).expect(t, http.StatusUnauthorized, "SESSION_REPLACED")
	claim := cache.Presence{NodeID: req.NodeID, PlayerID: req.PlayerID, Name: "Racer", AccountID: req.AccountID}
	reserve := func() {
		t.Helper()
		if result, err := h.api.cluster.ClaimPresence(t.Context(), claim); err != nil || result != cache.Claimed {
			t.Fatalf("claim %+v: %v, %v", claim, result, err)
		}
	}
	reserve()
	h.call(path, req).expect(t, http.StatusUnauthorized, "SESSION_REPLACED")
	if err := h.api.cluster.ReleasePresence(t.Context(), claim); err != nil {
		t.Fatal(err)
	}
	claim.NodeID = contract.LobbyNodeID
	reserve()
	h.redis.FastForward(time.Second)
	var result contract.OK
	h.call(path, req).expect(t, http.StatusOK, "").json(t, &result)
	if !result.OK || h.redis.TTL(h.prefix+"presence-account:acct") != cache.PresenceTTL-time.Second {
		t.Fatal("the check must confirm ownership without extending it")
	}

	if marked, err := h.api.cluster.ReplaceAccount(t.Context(), req.AccountID, claim.Name); err != nil || !marked {
		t.Fatalf("replace: %v, %v", marked, err)
	}
	h.call(path, req).expect(t, http.StatusUnauthorized, "SESSION_REPLACED")
	claim.PlayerID = "p2"
	reserve()
	h.call(path, req).expect(t, http.StatusUnauthorized, "SESSION_REPLACED")
	req.PlayerID = claim.PlayerID
	h.call(path, req).expect(t, http.StatusOK, "")
	h.redis.SetError("ERR down")
	h.call(path, req).expect(t, http.StatusServiceUnavailable, "DATA_SERVICE_UNAVAILABLE")
}

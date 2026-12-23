package api

import (
	"kartsim/internal/data/store"
	"net/http"
	"testing"
	"time"
)

func TestSeasonHTTP(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true, now: func() time.Time { return time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC) }})
	h.get("/api/season", nil).expect(t, http.StatusUnauthorized, "LOGIN_REQUIRED")
	h.post("/api/season/action", map[string]any{}, nil).expect(t, http.StatusUnauthorized, "LOGIN_REQUIRED")
	h.post("/api/season/pulse", nil, nil).expect(t, http.StatusUnauthorized, "LOGIN_REQUIRED")
	_, _, token := h.messengerUser()
	headers := bearerHeader(token)
	h.post("/api/season/pulse", nil, headers).expect(t, http.StatusOK, "")
	h.post("/api/season/action", map[string]any{"action": "attend"}, headers).expect(t, 400, "INVALID_REQUEST_ID")
	action := map[string]any{"action": "attend", "requestId": newUUID()}
	for range 2 {
		var receipt store.SeasonResult
		h.post("/api/season/action", action, headers).expect(t, 200, "").json(t, &receipt)
		if len(receipt.Stocks) != 1 || receipt.Stocks[0] != 32770 {
			t.Fatal(receipt)
		}
	}
	action["action"] = "pass"
	h.post("/api/season/action", action, headers).expect(t, 409, "REQUEST_ID_CONFLICT")
	var view struct {
		Account store.SeasonView
		Catalog struct {
			Offers []struct{ ID string }
			Tasks  []struct{ ID int }
		}
	}
	h.get("/api/season", headers).expect(t, 200, "").json(t, &view)
	if len(view.Catalog.Offers) != 59 || len(view.Catalog.Tasks) != 81 || view.Account.State.Attendance != 1 {
		t.Fatal("missing season data")
	}
	_, _, token = h.messengerUser()
	h.get("/api/season", bearerHeader(token)).expect(t, 200, "").json(t, fresh(&view))
	if view.Account.State.Attendance != 0 {
		t.Fatal("account isolation")
	}
}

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
	var missions struct{ Quests []questJSON }
	h.get("/api/quests", headers).expect(t, 200, "").json(t, &missions)
	seen, active := map[int]bool{}, 0
	for _, q := range missions.Quests {
		if seen[q.ID] {
			t.Fatal("duplicate quest", q.ID)
		}
		seen[q.ID] = true
		if q.ID >= 2178 && q.ID <= 2211 {
			if q.PeriodEnd <= q.PeriodStart || len(q.Rewards) == 0 {
				t.Fatal(q)
			}
			active++
		}
	}
	if active == 0 || !seen[9301] {
		t.Fatal("missing quests", seen)
	}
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

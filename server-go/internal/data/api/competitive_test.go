package api

import (
	"bytes"
	"encoding/base64"
	"kartsim/internal/data/datatest"
	"kartsim/internal/data/store"
	"os"
	"testing"
	"time"
)

// competitive.ksv is a synthetic 105 s record encoded with the browser's
// encodeRunReplay (kart 1644, speed 7, 1,121 stamps including countdown).
func TestCompetitiveHTTP(t *testing.T) {
	clock := newFakeClock(time.Date(2026, 12, 25, 3, 0, 0, 0, time.UTC))
	h := newHarness(t, harnessOptions{mysql: true, now: clock.now})
	id, _, token := h.messengerUser()
	auth := bearerHeader(token)
	const endpoint = "/api/timeattack/competitive"
	h.get(endpoint, nil).expect(t, 401, "LOGIN_REQUIRED")
	h.get(endpoint, auth).expect(t, 200, "")
	h.claimStarter(token, 2, 6, 4)
	h.setWallet(id, store.Wallet{Lucci: 1200})
	raw, err := os.ReadFile("testdata/competitive.ksv")
	if err != nil {
		t.Fatal(err)
	}
	key := uuid()
	enter := map[string]any{"season": 509, "week": 1, "requestId": key, "kart": 1644, "trackId": "nemo_I01"}
	h.post(endpoint+"/enter", enter, auth).expect(t, 409, "COMPETITIVE_KART")
	datatest.Exec(t, h.db, `INSERT INTO inventory_items(account_id,category,item_id,system_key,quantity,source,created_at,updated_at) VALUES(?,3,1644,'',1,'test',0,0)`, id)
	datatest.Exec(t, h.db, `UPDATE account_profiles SET json=JSON_SET(json,'$.equipment.itemIds."3"',1644) WHERE account_id=?`, id)
	h.post(endpoint+"/enter", enter, auth).expect(t, 200, "")
	clock.advance(114 * time.Second)
	body := map[string]any{"trackId": "nemo_I01", "kart": map[string]any{"itemId": 1644}, "speed": 7, "requestId": key, "mode": "competitive", "boosterCount": 28, "crashCount": 0, "elapsedMs": 105000}
	settle := func() response { return h.post("/api/timeattack/settle", body, auth) }
	settle().expect(t, 400, "INVALID_REPLAY")
	body["replay"] = base64.StdEncoding.EncodeToString(raw)
	body["elapsedMs"] = 105001
	settle().expect(t, 400, "INVALID_REPLAY")
	body["elapsedMs"] = 105000
	var r store.TimeAttackResult
	settle().expect(t, 200, "").json(t, &r)
	if r.Contest == nil || r.Contest.Points != 10507 || r.Contest.Grade != 3 || r.Contest.Total != 0 {
		t.Fatalf("wrong drive %+v", r.Contest)
	}
	settle().expect(t, 200, "")
	h.post(endpoint+"/enter", enter, auth).expect(t, 409, "REQUEST_ID_CONFLICT")
	const own = endpoint + "?season=509&week=1&ghost=nemo_I01"
	if b := h.get(own, auth).expect(t, 200, ""); !bytes.Equal(raw, b.body) {
		t.Fatal("personal replay differs")
	}
	_, _, other := h.messengerUser()
	h.get(own, bearerHeader(other)).expect(t, 404, "REPLAY_NOT_FOUND")
	h.get(endpoint+"?season=509&week=2&ghost=nemo_I01", auth).expect(t, 404, "REPLAY_NOT_FOUND")
}

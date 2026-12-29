package api

import (
	"bytes"
	"crypto/rand"
	"encoding/json"
	"fmt"
	"mime/multipart"
	"os"
	"strings"
	"testing"

	"kartsim/internal/data/airuns"
	"kartsim/internal/data/store"
)

func aiFixture(t *testing.T, name string) []byte {
	t.Helper()
	b, err := os.ReadFile("../../../../testdata/ai-runs/" + name)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

// aiKeys is source with more key edges at the end of its last tick.
func aiKeys(t *testing.T, source []byte, edges string) []byte {
	t.Helper()
	end := []byte("]}]}\n")
	if !bytes.HasSuffix(source, end) {
		t.Fatal("unexpected fixture ending")
	}
	return append(bytes.TrimSuffix(bytes.Clone(source), end), edges+string(end)...)
}

// aiOwn is source with keys of this test run alone: the same 指法 is refused
// across accounts, and the test database is shared.
func aiOwn(t *testing.T, source []byte) []byte {
	t.Helper()
	random := make([]byte, 16)
	if _, err := rand.Read(random); err != nil {
		t.Fatal(err)
	}
	var edges strings.Builder
	for _, b := range random {
		fmt.Fprintf(&edges, `,{"action":%d,"down":%t}`, b&3, b&4 != 0)
	}
	return aiKeys(t, source, edges.String())
}

// aiVariant is source with another key timeline: n more taps on its last tick.
func aiVariant(t *testing.T, source []byte, n int) []byte {
	t.Helper()
	return aiKeys(t, source, strings.Repeat(`,{"action":8,"down":true},{"action":8,"down":false}`, n))
}
func aiForm(t *testing.T, token, key, filename string, file []byte, fields map[string]string) ([]byte, map[string]string) {
	t.Helper()
	var b bytes.Buffer
	w := multipart.NewWriter(&b)
	for k, v := range fields {
		if err := w.WriteField(k, v); err != nil {
			t.Fatal(err)
		}
	}
	if file != nil {
		p, err := w.CreateFormFile(key, filename)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = p.Write(file); err != nil {
			t.Fatal(err)
		}
	}
	if err := w.Close(); err != nil {
		t.Fatal(err)
	}
	h := bearerHeader(token)
	h["Content-Type"] = w.FormDataContentType()
	return b.Bytes(), h
}

func TestAIRunHTTP(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true})
	owner, nickname, token := h.messengerUser()
	_, _, other := h.messengerUser()
	source := aiOwn(t, aiFixture(t, "input.json"))
	replay := aiFixture(t, "finished.ksv")
	upload := func(tok, request string, raw []byte) response {
		b, headers := aiForm(t, tok, "file", "指法.json", raw, map[string]string{"requestId": request})
		return send(t, "POST", h.public.URL+"/api/ai-runs", b, headers)
	}
	result := func(tok string, id int64, status string, elapsed, run int, file []byte) response {
		value, _ := json.Marshal(store.AIRunResult{Status: status, ElapsedMs: elapsed, RunMs: run, RuntimeVersion: "p3553-ai1-test"})
		b, headers := aiForm(t, tok, "replay", "run.ksv", file, map[string]string{"result": string(value)})
		return send(t, "POST", fmt.Sprintf("%s/api/ai-runs/%d/result", h.public.URL, id), b, headers)
	}
	list := func(tok, query string) []store.AIRun {
		var body struct {
			Rows  []store.AIRun
			Total int
		}
		h.get("/api/ai-runs?"+query, bearerHeader(tok)).expect(t, 200, "").json(t, &body)
		return body.Rows
	}
	var row, again store.AIRun
	request := newUUID()
	upload(token, request, source).expect(t, 200, "").json(t, &row)
	if row.AccountID != owner || row.Nickname != nickname || !row.Self || row.Status != "pending" || row.KartName == "" || row.TrackName == "" {
		t.Fatalf("bad row %+v", row)
	}
	upload(token, request, source).expect(t, 200, "").json(t, &again)
	if row.ID != again.ID {
		t.Fatal("upload retry duplicated record")
	}
	upload(token, request, append(bytes.Clone(source), ' ')).expect(t, 409, "AI_RUN_CONFLICT")
	path := fmt.Sprintf("/api/ai-runs/%d", row.ID)
	h.get(path+"/source", nil).expect(t, 401, "")
	got := h.get(path+"/source", bearerHeader(other)).expect(t, 200, "")
	if !bytes.Equal(got.body, source) {
		t.Fatal("original file changed")
	}
	h.get(path+"/replay", bearerHeader(other)).expect(t, 404, "AI_RUN_NOT_FOUND")
	result(other, row.ID, "finished", 32, 32, replay).expect(t, 404, "AI_RUN_NOT_FOUND")
	send(t, "DELETE", h.public.URL+path, nil, bearerHeader(other)).expect(t, 404, "AI_RUN_NOT_FOUND")
	result(token, row.ID, "finished", 16, 32, replay).expect(t, 400, "INVALID_AI_RESULT")
	result(token, row.ID, "finished", 32, 32, []byte("bad")).expect(t, 400, "INVALID_AI_RESULT")
	result(token, row.ID, "finished", 32, 32, replay).expect(t, 200, "")
	result(token, row.ID, "finished", 32, 32, replay).expect(t, 200, "")
	result(token, row.ID, "cancelled", 0, 0, nil).expect(t, 409, "AI_RUN_CONFLICT")
	got = h.get(path+"/replay", bearerHeader(other)).expect(t, 200, "")
	if !bytes.Equal(got.body, replay) {
		t.Fatal("replay changed")
	}
	// Every upload is retained, including recordings below rank ten.
	for i := 0; i < 11; i++ {
		upload(token, newUUID(), aiVariant(t, source, i+1)).expect(t, 200, "").json(t, &again)
		result(token, again.ID, "finished", 32, 32, replay).expect(t, 200, "")
	}
	rows := list(token, "mine=true&trackId=village_R01&laps=2&speed=7&booster=0")
	if len(rows) != 10 || rows[0].ID != row.ID || rows[0].Rank != 1 {
		t.Fatalf("rank/tie order: %+v", rows)
	}
	rows = list(token, "mine=true&page=2")
	if len(rows) != 2 || rows[1].Rank != 12 || !rows[1].HasReplay {
		t.Fatalf("retention/pagination: %+v", rows)
	}
	h.get(fmt.Sprintf("/api/ai-runs/%d/replay", rows[1].ID), bearerHeader(other)).expect(t, 200, "")
	if len(list(other, "mine=true")) != 0 || len(list(token, "laps=3")) != 0 {
		t.Fatal("filters leaked rows")
	}
	// Incomplete runs and cancellation have no ranking.
	upload(token, newUUID(), aiVariant(t, source, 12)).expect(t, 200, "").json(t, &again)
	result(token, again.ID, "unfinished", 0, 16, aiFixture(t, "unfinished.ksv")).expect(t, 400, "INVALID_AI_RESULT")
	result(token, again.ID, "unfinished", 0, 32, aiFixture(t, "unfinished.ksv")).expect(t, 200, "")
	upload(token, newUUID(), aiVariant(t, source, 13)).expect(t, 200, "").json(t, &again)
	result(token, again.ID, "cancelled", 0, 0, nil).expect(t, 200, "")
	upload(token, newUUID(), aiVariant(t, source, 14)).expect(t, 200, "").json(t, &again)
	rows = list(token, "mine=true&page=2")
	for _, r := range rows {
		if r.Status != "finished" && r.Rank != 0 {
			t.Fatal("unfinished/pending ranked")
		}
	}
	var count int
	if err := h.db.QueryRow("SELECT COUNT(*) FROM timeattack_records WHERE account_id=?", owner).Scan(&count); err != nil {
		t.Fatal(err)
	}
	if count != 0 {
		t.Fatal("AI run entered ordinary ranking")
	}
	send(t, "DELETE", h.public.URL+path, nil, bearerHeader(token)).expect(t, 200, "")
	h.get(path+"/source", bearerHeader(other)).expect(t, 404, "AI_RUN_NOT_FOUND")
	// Authentication, size, malformed data and unavailable content are checked server-side.
	upload("", newUUID(), source).expect(t, 401, "")
	upload(token, newUUID(), []byte("bad")).expect(t, 400, "INVALID_AI_INPUT")
	upload(token, newUUID(), bytes.Repeat([]byte(" "), airuns.MaxFileBytes+1)).expect(t, 400, "INVALID_AI_INPUT")
	upload(token, newUUID(), bytes.ReplaceAll(source, []byte("village_R01"), []byte("unknown_track"))).expect(t, 400, "")
	upload(token, newUUID(), bytes.ReplaceAll(source, []byte("1587"), []byte("32767"))).expect(t, 400, "INVALID_AI_INPUT")
	h.get("/api/ai-runs?speed=invalid", bearerHeader(token)).expect(t, 400, "")
	h.get("/api/ai-runs?status=invalid", bearerHeader(token)).expect(t, 400, "")
	finishedRows := list(token, "status=finished&page=2")
	if len(finishedRows) != 1 || finishedRows[0].Rank != 11 || finishedRows[0].Status != "finished" {
		t.Fatalf("finished-only ranking: %+v", finishedRows)
	}
	if pending := list(token, "status=pending"); len(pending) != 1 || pending[0].Rank != 0 {
		t.Fatalf("pending filter: %+v", pending)
	}
	// Selection is independent from the immutable uploaded file. Paper karts
	// are rejected by resource identity even when their display name is vague.
	selectedUpload := func(request, selection string) response {
		b, headers := aiForm(t, token, "file", "selected.json", source,
			map[string]string{"requestId": request, "selection": selection})
		return send(t, "POST", h.public.URL+"/api/ai-runs", b, headers)
	}
	for _, id := range []int{321, 795, 886} {
		selectedUpload(newUUID(), fmt.Sprintf(`{"trackId":"village_R01","kartId":%d}`, id)).expect(t, 400, "AI_KART_NOT_ALLOWED")
	}
	selectedUpload(newUUID(), `{"trackId":"village_R01"}`).expect(t, 400, "INVALID_AI_INPUT")
	selectedUpload(newUUID(), `{"trackId":"village_R01","kartId":0}`).expect(t, 200, "").json(t, &again)
	if again.KartID != 0 || again.KartName != "练习用卡丁车 V1" {
		t.Fatalf("unexpected practice kart: %+v", again)
	}
	// A recording made with kart 0 resolves to the same run without an explicit selection.
	upload(token, newUUID(), bytes.ReplaceAll(source, []byte("1587"), []byte("0"))).expect(t, 409, "AI_RUN_DUPLICATE")
	result(token, again.ID, "finished", 32, 32, replay).expect(t, 400, "INVALID_AI_RESULT")
	send(t, "DELETE", fmt.Sprintf("%s/api/ai-runs/%d", h.public.URL, again.ID), nil, bearerHeader(token)).expect(t, 200, "")
	selectedUpload(newUUID(), `{"trackId":"unknown_track","kartId":1228}`).expect(t, 400, "")
	selectedUpload(newUUID(), `{"trackId":"village_R01","kartId":1228,"tuning":{}}`).expect(t, 400, "INVALID_AI_INPUT")
	for _, bad := range []string{`"laps":0`, `"laps":10`, `"speed":-1`, `"speed":10`, `"booster":2`} {
		selectedUpload(newUUID(), `{"trackId":"village_R01","kartId":1228,`+bad+`}`).expect(t, 400, "INVALID_AI_INPUT")
	}
	configuredRequest := newUUID()
	configured := `{"trackId":"village_R02","kartId":1228,"laps":3,"speed":4,"booster":1}`
	selectedUpload(configuredRequest, configured).expect(t, 200, "").json(t, &again)
	if again.TrackID != "village_R02" || again.KartID != 1228 || again.Laps != 3 || again.Speed != 4 || again.Booster != 1 {
		t.Fatalf("Ready settings were not preserved: %+v", again)
	}
	selectedUpload(configuredRequest, configured).expect(t, 200, "")
	selectedUpload(configuredRequest, `{"trackId":"village_R02","kartId":1228,"laps":2,"speed":4,"booster":1}`).expect(t, 409, "AI_RUN_CONFLICT")
	selectedRequest := newUUID()
	selectedUpload(selectedRequest, `{"trackId":"village_R02","kartId":1228}`).expect(t, 200, "").json(t, &again)
	if again.TrackID != "village_R02" || again.KartID != 1228 || again.Laps != 2 {
		t.Fatalf("selection was not preserved: %+v", again)
	}
	selectedPath := fmt.Sprintf("/api/ai-runs/%d", again.ID)
	if !bytes.Equal(h.get(selectedPath+"/source", bearerHeader(other)).expect(t, 200, "").body, source) {
		t.Fatal("selection rewrote the original file")
	}
	selectedUpload(selectedRequest, `{"trackId":"village_R02","kartId":1228}`).expect(t, 200, "")
	selectedUpload(selectedRequest, `{"trackId":"village_R01","kartId":1228}`).expect(t, 409, "AI_RUN_CONFLICT")
	selectedUpload(selectedRequest, `{"trackId":"village_R02","kartId":1587}`).expect(t, 409, "AI_RUN_CONFLICT")
	result(token, again.ID, "finished", 32, 32, replay).expect(t, 400, "INVALID_AI_RESULT")
	result(token, again.ID, "cancelled", 0, 0, nil).expect(t, 200, "")
	send(t, "DELETE", h.public.URL+selectedPath, nil, bearerHeader(token)).expect(t, 200, "")

	// The same 指法 (the same keys in the same race) is refused, whoever sends it
	// and whatever else the file says, while a pending, finished or unfinished
	// record of it exists. Above, the same keys were accepted for other races.
	duplicate := func(tok string, raw []byte, self bool) {
		t.Helper()
		got := upload(tok, newUUID(), raw).expect(t, 409, "AI_RUN_DUPLICATE")
		var body struct{ Self *bool }
		got.json(t, &body)
		if body.Self == nil || *body.Self != self {
			t.Fatalf("own record in the way: want self %v in %s", self, got.body)
		}
	}
	for _, n := range []int{1, 12, 14} { // finished, unfinished, pending
		duplicate(token, aiVariant(t, source, n), true)
		duplicate(other, aiVariant(t, source, n), false)
	}
	duplicate(other, bytes.ReplaceAll(aiVariant(t, source, 1), []byte(`"raceMs":1`), []byte(`"raceMs" : 2`)), false)
	// A cancelled record never ran to its end and a deleted one is gone: both leave the 指法 free.
	upload(other, newUUID(), aiVariant(t, source, 13)).expect(t, 200, "")
	duplicate(token, aiVariant(t, source, 13), false)
	upload(other, newUUID(), source).expect(t, 200, "").json(t, &again)
	duplicate(token, source, false)
	send(t, "DELETE", fmt.Sprintf("%s/api/ai-runs/%d", h.public.URL, again.ID), nil, bearerHeader(other)).expect(t, 200, "")
	upload(token, newUUID(), source).expect(t, 200, "")
	// Records saved before input_hash existed get theirs when their race and length is uploaded again.
	if _, err := h.db.Exec("UPDATE ai_runs SET input_hash='' WHERE account_id=?", owner); err != nil {
		t.Fatal(err)
	}
	duplicate(other, aiVariant(t, source, 1), false)
	duplicate(token, source, true)
	var unfilled, otherRace int
	if err := h.db.QueryRow("SELECT COUNT(*) FROM ai_runs WHERE account_id=? AND input_hash='' AND track_id='village_R01'", owner).Scan(&unfilled); err != nil {
		t.Fatal(err)
	}
	if err := h.db.QueryRow("SELECT COUNT(*) FROM ai_runs WHERE account_id=? AND input_hash=''", owner).Scan(&otherRace); err != nil {
		t.Fatal(err)
	}
	if unfilled != 0 || otherRace != 1 {
		t.Fatalf("input hashes filled in: %d left in the uploaded race, %d in all (the village_R02 run)", unfilled, otherRace)
	}
}

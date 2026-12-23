package api

import (
	"encoding/json"
	"net/http"
	"strings"
	"testing"

	"kartsim/internal/data/datatest"
	"kartsim/internal/data/lottery"
	"kartsim/internal/data/store"
)

type bingoFirstChoice struct{}

func (bingoFirstChoice) Int64N(int64) int64 { return 0 }

func bingoHTTPData(t *testing.T) *lottery.Data {
	t.Helper()
	data, err := lottery.Default()
	if err != nil {
		t.Fatal(err)
	}
	encoded, err := json.Marshal(data)
	if err != nil {
		t.Fatal(err)
	}
	var raw map[string]any
	if err = json.Unmarshal(encoded, &raw); err != nil {
		t.Fatal(err)
	}
	bingo := raw["bingo"].(map[string]any)
	probabilities := make([]int, 25)
	for i := range probabilities {
		probabilities[i] = 10000
	}
	bingo["duplicateProbs"] = probabilities
	for _, value := range bingo["sets"].([]any) {
		value.(map[string]any)["mileagePoints"] = 3
	}
	sets := map[int]bool{}
	for _, value := range raw["lotteries"].([]any) {
		row := value.(map[string]any)
		if data.IsBingoItem(int(row["itemId"].(float64))) {
			for _, id := range row["sets"].([]any) {
				sets[int(id.(float64))] = true
			}
		}
	}
	for _, value := range raw["rewardSets"].([]any) {
		row := value.(map[string]any)
		if sets[int(row["id"].(float64))] {
			row["rewards"] = []map[string]int{{"stockId": 10775, "weight": 1}}
		}
	}
	encoded, err = json.Marshal(raw)
	if err != nil {
		t.Fatal(err)
	}
	copy, err := lottery.Parse(encoded)
	if err != nil {
		t.Fatal(err)
	}
	return copy
}

func bingoJSONObject(t *testing.T, r response) map[string]any {
	t.Helper()
	var out map[string]any
	r.expect(t, http.StatusOK, "").json(t, &out)
	return out
}

func assertBingoArrays(t *testing.T, state map[string]any) {
	t.Helper()
	board := state["board"].(map[string]any)
	for _, key := range []string{"cells", "lines", "completedLines", "rewardedLines"} {
		if _, ok := board[key].([]any); !ok {
			t.Fatalf("board.%s is not an array: %#v", key, board[key])
		}
	}
	if len(board["cells"].([]any)) != 25 || len(board["lines"].([]any)) != 12 {
		t.Fatalf("board dimensions %#v", board)
	}
	for _, entry := range board["lines"].([]any) {
		line := entry.(map[string]any)
		if len(line["cells"].([]any)) != 5 {
			t.Fatal("line must contain 5 cells")
		}
		if _, ok := line["rewards"].([]any); !ok {
			t.Fatal("line rewards missing")
		}
	}
}

func assertBingoResult(t *testing.T, body map[string]any) {
	t.Helper()
	assertBingoArrays(t, body["bingo"].(map[string]any))
	for _, key := range []string{"draws", "prizes"} {
		if _, ok := body[key].([]any); !ok {
			t.Fatalf("%s is not an array: %#v", key, body[key])
		}
	}
	for _, value := range body["draws"].([]any) {
		draw := value.(map[string]any)
		if _, ok := draw["bingo"].(map[string]any)["lines"].([]any); !ok {
			t.Fatal("draw.bingo.lines must be an array")
		}
	}
}

func TestBingoAuthenticationAndActivity(t *testing.T) {
	h := newHarness(t, harnessOptions{})
	h.get("/api/lottery/bingo", nil).expect(t, http.StatusUnauthorized, "LOGIN_REQUIRED")
	for _, path := range []string{"draw", "select"} {
		h.post("/api/lottery/bingo/"+path, map[string]any{}, nil).expect(t, http.StatusUnauthorized, "LOGIN_REQUIRED")
	}
	h.post("/api/lottery/bingo/claim", map[string]any{"mode": "board"}, nil).expect(t, http.StatusUnauthorized, "LOGIN_REQUIRED")
	closed := lotterySettings{lottery.ActivityBingo: store.LotteryActivity{Enabled: false}}
	for _, id := range []int{1241, 1242} {
		if h.api.lotteryOpen(closed, id, 1) {
			t.Fatalf("Bingo item %d ignores closed activity", id)
		}
	}
	for _, stockID := range []int{32323, 32324} {
		if pack, ok := h.api.lottery.Pack(stockID); ok && h.api.packOpen(closed, pack, 1) {
			t.Fatalf("Bingo pack %d ignores closed activity", stockID)
		}
	}
}

func TestBingoHTTPStateDrawClaimAndDaily(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true, lotteryRand: func() lottery.Rand { return bingoFirstChoice{} }})
	h.api.lottery = bingoHTTPData(t)
	id, _, token := h.messengerUser()
	auth := bearerHeader(token)
	state := bingoJSONObject(t, h.get("/api/lottery/bingo", auth))
	assertBingoArrays(t, state)
	if state["eventId"] != float64(16) || state["setId"] != float64(1) || len(state["sets"].([]any)) != 5 ||
		state["board"].(map[string]any)["lastNumber"] != nil {
		t.Fatalf("initial %#v", state)
	}
	selectID := newUUID()
	selected := bingoJSONObject(t, h.post("/api/lottery/bingo/select", map[string]any{"requestId": selectID, "setId": 2}, auth))
	assertBingoResult(t, selected)
	if selected["bingo"].(map[string]any)["setId"] != float64(2) || len(selected["draws"].([]any)) != 0 || len(selected["prizes"].([]any)) != 0 {
		t.Fatalf("selected %#v", selected)
	}
	empty := bingoJSONObject(t, h.post("/api/lottery/bingo/draw", map[string]any{"requestId": newUUID(), "itemId": 1241, "count": 1}, auth))
	assertBingoResult(t, empty)
	if empty["stopped"].(map[string]any)["code"] != "INSUFFICIENT_ITEMS" || len(empty["draws"].([]any)) != 0 {
		t.Fatalf("empty %#v", empty)
	}
	for _, count := range []int{0, 2, 11} {
		h.post("/api/lottery/bingo/draw", map[string]any{"requestId": newUUID(), "itemId": 1241, "count": count}, auth).expect(t, http.StatusBadRequest, "INVALID_COUNT")
	}
	h.post("/api/lottery/bingo/select", map[string]any{"requestId": newUUID(), "setId": 999}, auth).expect(t, http.StatusBadRequest, "INVALID_BINGO_SET")
	h.post("/api/lottery/bingo/claim", map[string]any{"requestId": newUUID(), "mode": "board"}, auth).expect(t, http.StatusConflict, "BINGO_NOT_READY")
	h.post("/api/lottery/bingo/claim", map[string]any{"requestId": newUUID(), "mode": "invalid"}, auth).expect(t, http.StatusBadRequest, "INVALID_BINGO_MODE")
	h.post("/api/lottery/daily", map[string]any{"activity": "bingo"}, auth).expect(t, http.StatusOK, "")
	h.post("/api/lottery/daily", map[string]any{"activity": "gacha"}, auth).expect(t, http.StatusConflict, "ALREADY_CLAIMED")
	state = bingoJSONObject(t, h.get("/api/lottery/bingo", auth))
	if state["daily"].(map[string]any)["available"] != false || state["daily"].(map[string]any)["claimed"] != true {
		t.Fatal("daily state did not update")
	}
	event := bingoJSONObject(t, h.post("/api/lottery/bingo/draw", map[string]any{"requestId": newUUID(), "itemId": 1242, "count": 1}, auth))
	assertBingoResult(t, event)
	if event["bingo"].(map[string]any)["points"] != float64(0) || len(event["draws"].([]any)) != 1 {
		t.Fatalf("event %#v", event)
	}
	h.post("/api/lottery/bingo/select", map[string]any{"requestId": newUUID(), "setId": 1}, auth).expect(t, http.StatusConflict, "BINGO_BOARD_LOCKED")
	datatest.Exec(t, h.db, `INSERT INTO inventory_items(account_id,category,item_id,system_key,quantity,expires_at,source,created_at,updated_at) VALUES(?,24,1241,'',10,NULL,'test',0,0)`, id)
	drawID := newUUID()
	regular := bingoJSONObject(t, h.post("/api/lottery/bingo/draw", map[string]any{"requestId": drawID, "itemId": 1241, "count": 10}, auth))
	assertBingoResult(t, regular)
	if regular["bingo"].(map[string]any)["points"] != float64(3) || len(regular["draws"].([]any)) != 3 || regular["stopped"].(map[string]any)["code"] != "BINGO_MILEAGE_READY" {
		t.Fatalf("regular %#v", regular)
	}
	claimID := newUUID()
	claimed := bingoJSONObject(t, h.post("/api/lottery/bingo/claim", map[string]any{"requestId": claimID, "mode": "mileage"}, auth))
	assertBingoResult(t, claimed)
	if len(claimed["prizes"].([]any)) != 1 || len(claimed["draws"].([]any)) != 0 || claimed["bingo"].(map[string]any)["points"] != float64(0) {
		t.Fatalf("claim %#v", claimed)
	}
	for _, body := range []map[string]any{
		bingoJSONObject(t, h.post("/api/lottery/bingo/draw", map[string]any{"requestId": drawID, "itemId": 1241, "count": 10}, auth)),
		bingoJSONObject(t, h.post("/api/lottery/bingo/claim", map[string]any{"requestId": claimID, "mode": "mileage"}, auth)),
	} {
		assertBingoResult(t, body)
	}
	state = bingoJSONObject(t, h.get("/api/lottery/bingo", auth))
	assertBingoArrays(t, state)
	if state["points"] != float64(0) || state["board"].(map[string]any)["lastNumber"] != nil {
		t.Fatal("replay changed reset card")
	}
	_, adminToken := h.adminUser()
	admin := bearerHeader(adminToken)
	for _, kind := range []string{"bingo-select", "bingo-board", "bingo-mileage"} {
		body := bingoJSONObject(t, h.get("/api/admin/lottery-draws?kind="+kind+"&account="+id, admin))
		for _, value := range body["items"].([]any) {
			row := value.(map[string]any)
			if row["refName"] != "BINGO2" || !strings.HasPrefix(row["summary"].(string), "BINGO2 ") {
				t.Fatal("wrong admin label")
			}
		}
	}
}

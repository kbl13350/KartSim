package api

import (
	"bytes"
	"fmt"
	"testing"
	"time"

	"kartsim/internal/data/store"
)

func TestAILeaderboardRefreshAndRanks(t *testing.T) {
	// Tie both the elapsed time and creation time so the run ID decides order.
	clock := newFakeClock(time.Now())
	h := newHarness(t, harnessOptions{mysql: true, now: clock.now})
	alice, _, a := h.messengerUser()
	bob, _, b := h.messengerUser()
	source := aiOwn(t, aiFixture(t, "input.json"))
	replay := aiFixture(t, "finished.ksv")
	const endpoint = "/api/ai-runs"
	// Reserve a different lap count from the two-lap fixture used by
	// TestAIRunHTTP. That test also checks totals without any race filters,
	// so keep both tests sequential within this package.
	const race = "trackId=village_R01&laps=9&speed=7"
	const board = race + "&booster=0&status=finished"
	const pending = race + "&booster=0&status=pending&mine=true"
	list := func(token, query string, total, size int) []store.AIRun {
		t.Helper()
		var page struct {
			Rows  []store.AIRun
			Total int
		}
		h.get(endpoint+"?"+query, bearerHeader(token)).expect(t, 200, "").json(t, &page)
		if page.Total != total || page.Rows == nil || len(page.Rows) != size {
			t.Fatalf("%s: want %d rows of %d, got %+v", query, size, total, page)
		}
		return page.Rows
	}
	upload := func(token string, raw []byte, booster int) int64 {
		t.Helper()
		body, headers := aiForm(t, token, "file", "run.json", raw, map[string]string{
			"requestId": newUUID(),
			"selection": fmt.Sprintf(`{"trackId":"village_R01","kartId":1587,"laps":9,"speed":7,"booster":%d}`, booster),
		})
		var row store.AIRun
		h.post(endpoint, body, headers).expect(t, 200, "").json(t, &row)
		return row.ID
	}
	finish := func(token string, id int64) {
		t.Helper()
		body, headers := aiForm(t, token, "replay", "run.ksv", replay, map[string]string{
			"result": `{"status":"finished","elapsedMs":32,"runMs":32,"runtimeVersion":"p3553-ai1-test"}`,
		})
		h.post(fmt.Sprintf("%s/%d/result", endpoint, id), body, headers).expect(t, 200, "")
	}

	// Prime empty pages before each transition, including the owner's view.
	list(b, board, 0, 0)
	list(a, pending, 0, 0)
	first := upload(a, source, 0)
	if row := list(a, pending, 1, 1)[0]; row.ID != first || row.Rank != 0 || row.HasReplay {
		t.Fatalf("pending upload: %+v", row)
	}
	list(b, pending, 0, 0)
	list(b, board, 0, 0)
	finish(a, first)
	list(a, pending, 0, 0)
	if row := list(b, board, 1, 1)[0]; row.ID != first || row.Rank != 1 || row.Self || !row.HasReplay {
		t.Fatalf("new result as another player: %+v", row)
	}
	finish(a, first) // idempotent retry against an already populated page
	if row := list(a, board, 1, 1)[0]; row.ID != first || !row.Self {
		t.Fatalf("result after retry: %+v", row)
	}

	second := upload(b, aiVariant(t, source, 1), 0)
	finish(b, second)
	for _, viewer := range []string{a, b, a} {
		rows := list(viewer, board, 2, 2)
		if rows[0].ID != first || rows[0].AccountID != alice || rows[0].Self != (viewer == a) ||
			rows[1].ID != second || rows[1].AccountID != bob || rows[1].Self != (viewer == b) {
			t.Fatalf("shared page leaked viewer state: %+v", rows)
		}
	}
	if row := list(b, board+"&mine=true", 1, 1)[0]; row.ID != second || row.Rank != 2 || !row.Self {
		t.Fatalf("personal page lost global rank: %+v", row)
	}
	// The same keys in another race configuration have an independent rank.
	other := upload(b, source, 1)
	finish(b, other)
	all := list(b, race+"&status=finished&mine=true", 2, 2)
	if all[0].ID != second || all[0].Rank != 2 || all[1].ID != other || all[1].Rank != 1 {
		t.Fatalf("mixed configurations: %+v", all)
	}

	list(b, board+"&page=2", 2, 0)
	var last int64
	for i := 2; i <= 10; i++ {
		last = upload(a, aiVariant(t, source, i), 0)
		finish(a, last)
	}
	if row := list(b, board+"&page=2", 11, 1)[0]; row.ID != last || row.Rank != 11 || row.Self {
		t.Fatalf("tied result on page two: %+v", row)
	}
	list(b, board, 11, 10)
	list(b, board+"&mine=true", 1, 1)
	send(t, "DELETE", fmt.Sprintf("%s%s/%d", h.public.URL, endpoint, first), nil, bearerHeader(a)).expect(t, 200, "")
	list(b, board+"&page=2", 10, 0)
	if row := list(b, board+"&mine=true", 1, 1)[0]; row.ID != second || row.Rank != 1 {
		t.Fatalf("personal rank after deleting the leader: %+v", row)
	}
	checkFiles := func() {
		t.Helper()
		page := list(b, board, 10, 10)
		if page[0].ID != second || page[9].ID != last || page[9].Rank != 10 {
			t.Fatalf("page boundary after deletion: %+v", page)
		}
		path := fmt.Sprintf("%s/%d", endpoint, page[9].ID)
		if !bytes.Equal(h.get(path+"/source", bearerHeader(b)).expect(t, 200, "").body, aiVariant(t, source, 10)) ||
			!bytes.Equal(h.get(path+"/replay", bearerHeader(b)).expect(t, 200, "").body, replay) {
			t.Fatal("rank change broke the link from a run ID to its files")
		}
	}
	checkFiles()
	h.redis.FlushAll() // a cold Redis must serve the same page from MySQL
	checkFiles()
}

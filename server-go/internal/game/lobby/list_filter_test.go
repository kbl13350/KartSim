package lobby

import (
	"strconv"
	"testing"
)

func TestListRoomFiltersBeforePagination(t *testing.T) {
	h := newHarness(t)
	guest := h.connect("Guest")
	for i := range 24 {
		req := createRequest(nil)
		if i%2 == 0 {
			req["channelName"] = "speedTeamCombine"
			req["mode"] = "team"
		} else if i == 1 {
			req["password"] = "2468"
		}
		h.must(h.connect("Host"+strconv.Itoa(i)), req)
	}
	for _, tc := range []struct {
		channel, privacy   string
		page, total, count int
	}{
		{"", "", 0, 24, 10}, {"speedTeamCombine", "", 1, 12, 2}, {"speedIndiCombine", "open", 1, 11, 1},
		{"speedIndiCombine", "locked", 0, 1, 1}, {"speedTeamCombine", "locked", 0, 0, 0}, {"", "open", 2, 23, 3},
	} {
		req := map[string]any{"type": "list-ordinary", "page": tc.page}
		if tc.channel != "" {
			req["channelName"] = tc.channel
		}
		if tc.privacy != "" {
			req["privacy"] = tc.privacy
		}
		result := h.must(guest, req)
		rooms := result["rooms"].([]any)
		if result["total"] != float64(tc.total) || len(rooms) != tc.count {
			t.Fatalf("%#v got %v / %d", tc, result["total"], len(rooms))
		}
		for _, row := range rooms {
			r := row.(map[string]any)
			if tc.channel != "" && r["channelName"] != tc.channel || tc.privacy != "" && r["locked"] != (tc.privacy == "locked") {
				t.Fatalf("wrong row %#v", r)
			}
		}
	}
	if h.codeOfJSON(guest, `{"type":"list-ordinary","page":0,"privacy":"oops"}`) != "INVALID_PRIVACY" {
		t.Fatal("accepted invalid filter")
	}
}

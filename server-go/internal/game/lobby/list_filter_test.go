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

func TestListRoomOrderBeforePagination(t *testing.T) {
	for _, tc := range []struct{ command, gameplay string }{
		{"list-ordinary", "ordinary"},
		{"list-gameplay", "grip"},
	} {
		t.Run(tc.command, func(t *testing.T) {
			h := newHarness(t)
			guest := h.connect("Guest")
			create := func(name string, capacity int) *room {
				host := h.connect(name)
				h.command(host, createRequest(map[string]any{
					"name": name, "capacity": capacity, "gameplay": tc.gameplay,
				}))
				return h.lobby.rooms[host.roomID]
			}
			fill := func(name string) *room {
				r := create(name, 2)
				h.command(h.connect(name+"Guest"), map[string]any{"type": "join", "roomId": r.id})
				return r
			}

			fill("RacingFull").phase = "racing"
			fill("FullA")
			create("Away", 8).away = &awayRoom{}
			for i := range 8 {
				create("Open"+strconv.Itoa(i), 8)
			}
			fill("FullB")
			create("Open8", 4)

			for page, want := range [][]string{
				{"Open0", "Open1", "Open2", "Open3", "Open4", "Open5", "Open6", "Open7", "Open8", "FullA"},
				{"FullB", "RacingFull", "Away"},
			} {
				result := h.must(guest, map[string]any{"type": tc.command, "gameplay": tc.gameplay, "page": page})
				assertEqual(t, result["total"], 13)
				var names []string
				for _, row := range list(result["rooms"]) {
					names = append(names, object(row)["name"].(string))
				}
				assertEqual(t, names, want)
			}
		})
	}
}

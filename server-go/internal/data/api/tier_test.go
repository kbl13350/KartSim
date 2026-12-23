package api

import (
	"fmt"
	"testing"
	"time"

	"kartsim/internal/shared/competition"
)

func TestTierLobbyRealAccounts(t *testing.T) {
	for _, sid := range []int{82, 83} {
		t.Run(fmt.Sprint(sid), func(t *testing.T) {
			s := competition.TierByID(sid)
			h := newHarness(t, harnessOptions{mysql: true, now: func() time.Time { return time.UnixMilli(s.From) }})
			h.heartbeat("tier-node", "赛季节点", "http://tier.test:8788", 100)
			h.get("/api/tier?season=82", nil).expect(t, 401, "")
			_, _, token := h.messengerUser()
			h.get("/api/tier?season=82", bearerHeader(token)).expect(t, 200, "")
			h.get("/api/tier?season=999", bearerHeader(token)).expect(t, 400, "INVALID_SEASON_ACTION")
			h.post("/api/tier/claim", map[string]int{"season": sid}, bearerHeader(token)).expect(t, 409, "SEASON_LOCKED")
			var racers []*lobbyPlayer
			for i := range 8 {
				p := h.lobbyPlayer(fmt.Sprintf("t%d", i))
				result := p.request(map[string]any{"type": "tier-join", "season": sid, "mp": 4000})
				if result["type"] != "tier-queue" || result["mp"] != float64(1499) || result["waiting"] != true {
					t.Fatal(result)
				}
				racers = append(racers, p)
			}
			for _, p := range racers {
				room := p.waitFor("room")["room"].(map[string]any)
				if room["tierSeason"] != float64(sid) || room["channelName"] != s.Game().Channel || len(room["members"].([]any)) != 8 {
					t.Fatal("wrong assignment", room)
				}
				assignment := p.waitFor("race-host")
				if assignment["roomId"] != room["roomId"] || assignment["nodeId"] != "tier-node" {
					t.Fatal("wrong node")
				}
			}
		})
	}
}

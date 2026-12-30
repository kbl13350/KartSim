package lobby

import (
	"testing"
	"time"

	"kartsim/internal/shared/contract"
	"kartsim/internal/shared/ticket"
)

// connectOn is connect with the hello's "device" set to device.
func (h *harness) connectOn(name string, device any) *Client {
	h.t.Helper()
	c := h.newClient()
	hello := helloRequest(name, h.guestTicket())
	hello["device"] = device
	h.must(c, hello)
	return c
}

// deviceOf is the "device" of a room or roster member, nil when absent.
func deviceOf(t *testing.T, room map[string]any, key, playerID string) any {
	t.Helper()
	return memberOf(t, map[string]any{"members": room[key]}, playerID)["device"]
}

// Only "mobile" marks a player; every other value is ignored, not refused.
func TestHelloDevice(t *testing.T) {
	h := newHarness(t)
	players := []*Client{h.connectOn("Phone", "mobile"), h.connect("Desk")}
	for i, device := range []any{"tablet", "Mobile", "", nil, 5, true, map[string]any{"mobile": true}} {
		players = append(players, h.connectOn("Odd"+string(rune('A'+i)), device))
	}
	room := h.create(players[:8], "ordinary", "speedIndiCombine", 8)
	roomID := room["roomId"].(string)
	for _, c := range players[1:8] {
		room = h.command(c, map[string]any{"type": "join", "roomId": roomID})
	}
	if got := deviceOf(t, room, "members", players[0].playerID); got != "mobile" {
		t.Fatalf("phone player %v", got)
	}
	for _, c := range players[1:8] {
		if _, present := memberOf(t, room, c.playerID)["device"]; present {
			t.Fatalf("%s is marked: %v", c.name, memberOf(t, room, c.playerID))
		}
	}
}

// The sign goes with the room: member, frozen roster, the node (whose hello
// says nothing of it) and the room that comes back.
func TestDeviceTravelsWithTheRoom(t *testing.T) {
	g := newGlobalLobby(t)
	players := []*Client{g.home.connect("Player0"), g.home.connectOn("Player1", contract.DeviceMobile)}
	deskID, phoneID := players[0].playerID, players[1].playerID
	check := func(where string, room map[string]any, key string) {
		t.Helper()
		if desk, phone := deviceOf(t, room, key, deskID), deviceOf(t, room, key, phoneID); desk != nil || phone != "mobile" {
			t.Fatalf("%s: desktop %v, phone %v", where, desk, phone)
		}
	}
	room := g.home.joinAndReady(players, g.home.create(players, "ordinary", "speedIndiCombine", 4))
	check("lobby room", room, "members")
	roomID := room["roomId"].(string)
	// What they say carries it too, wherever the lines are kept.
	said := func(where string, line any, want any) {
		t.Helper()
		if got := object(line)["device"]; got != want {
			t.Fatalf("%s: line %v", where, line)
		}
	}
	for i, c := range players {
		event := g.home.must(c, map[string]any{"type": "chat", "roomId": roomID, "text": "hi"})
		said("lobby", event["message"], []any{nil, "mobile"}[i])
	}
	g.home.command(players[0], map[string]any{"type": "start", "roomId": roomID, "revision": room["revision"]})

	var nodes []*Client
	for i, c := range players {
		session, _, nodeRoom := g.enterNode(c.name, g.raceHost(c)["ticket"].(string))
		nodes = append(nodes, session)
		check("node room", nodeRoom, "members")
		check("roster", raceOf(nodeRoom), "roster")
		if want := map[int]string{1: contract.DeviceMobile}[i]; session.device != want {
			t.Fatalf("node session of %s: %q", c.name, session.device)
		}
		room = nodeRoom
	}
	said("on the node", list(room["chat"])[1], "mobile")
	raceID := raceOf(room)["raceId"]
	said("race chat", g.node.must(nodes[1], map[string]any{"type": "race-chat", "roomId": roomID, "raceId": raceID, "text": "go"})["message"], "mobile")
	for _, c := range nodes {
		g.node.command(c, map[string]any{"type": "loaded", "roomId": roomID, "raceId": raceID})
	}
	g.node.clock.Advance(countdown)
	for i, c := range nodes {
		g.node.command(c, map[string]any{"type": "finish", "roomId": roomID, "raceId": raceID, "elapsedMs": 60_000 + i})
	}
	g.node.clock.Advance(11 * time.Second)
	for _, c := range nodes {
		g.node.must(c, map[string]any{"type": "return-room", "roomId": roomID, "raceId": raceID})
	}
	// The lobby keeps its own marks: an older node returns the room without them.
	returned := g.fakes.returned()[0]
	if got := returned.Room.Members[1].Device; got != contract.DeviceMobile {
		t.Fatalf("returned member: %q", got)
	}
	returned.Room.Members[1].Device = ""
	g.home.lobby.ReturnHome(returned.HandoffID, returned.Room, "")
	check("room back home", object(g.home.sink(players[1]).last(t)["room"]), "members")

	// A new connection brings its own sign: the same account on the desktop has none.
	g.home.lobby.Disconnect(players[1])
	again := g.home.connect("Player1")
	joined := g.home.command(again, map[string]any{"type": "join", "roomId": roomID})
	if got := deviceOf(t, joined, "members", again.playerID); got != nil {
		t.Fatalf("after reconnecting without it: %v", got)
	}
	said("after the player left", list(joined["chat"])[1], "mobile")
}

// The ticket path of an account, the tier queue and the city's profile.
func TestDeviceOfAccountsTiersAndCity(t *testing.T) {
	h := newHarness(t)
	c := h.newClient()
	hello := helloRequest("ignored", h.sign(ticket.Claims{AccountID: "a", Nickname: "Phone"}))
	hello["device"] = "mobile"
	h.must(c, hello)
	if profile, _ := h.lobby.Profile(c); profile.Device != contract.DeviceMobile {
		t.Fatalf("city profile %+v", profile)
	}

	tiers := newHarness(t)
	players := tierPlayers(tiers, 80)
	players[3].device = contract.DeviceMobile
	tiers.clock.Advance(time.Second)
	r := tiers.lobby.rooms[players[3].roomID]
	if r == nil {
		t.Fatal("no tier match")
	}
	room := object(decodeObject(t, encode(roomReply(r)))["room"])
	for i, c := range players {
		want := map[int]any{3: "mobile"}[i]
		if deviceOf(t, room, "members", c.playerID) != want || deviceOf(t, raceOf(room), "roster", c.playerID) != want {
			t.Fatalf("tier player %d: %v", i, memberOf(t, room, c.playerID))
		}
	}
}

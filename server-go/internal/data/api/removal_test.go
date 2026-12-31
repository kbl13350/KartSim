package api

import (
	"strings"
	"testing"
	"time"

	"kartsim/internal/data/cache"
	"kartsim/internal/data/datatest"
	"kartsim/internal/data/store"
	"kartsim/internal/shared/contract"
)

const (
	deleteAccountPath = "/api/account/delete"
	deleteKartPath    = "/api/inventory/delete-kart"
)

func TestRemovalKartOwnershipAndProfile(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true})
	u := datatest.Unique()
	id := h.account("a_"+u, "A"+u, password, false)
	peer := h.account("b_"+u, "B"+u, password, false)
	token := h.login("a_"+u, password)
	header := bearerHeader(token)
	h.openMessenger(token) // the ordinary lobby socket is allowed
	datatest.Exec(t, h.db, `INSERT INTO inventory_items(account_id,category,item_id,system_key,quantity,source,created_at,updated_at)
 VALUES(?,3,837,'',2,'shop',1,1),(?,3,778,'',1,'starter',1,1),(?,3,837,'',1,'shop',1,1)`, id, id, peer)
	remove := func(item, n int) response {
		return h.post(deleteKartPath, map[string]any{"itemId": item, "quantity": n, "confirm": "DELETE"}, header)
	}
	save := func(raw string) {
		datatest.Exec(t, h.db, `INSERT INTO account_profiles(account_id,json,updated_at) VALUES(?,?,1) AS x
 ON DUPLICATE KEY UPDATE json=x.json`, id, raw)
	}
	qty := func(who string) int {
		return h.count("SELECT quantity FROM inventory_items WHERE account_id=? AND category=3 AND item_id=837", who)
	}
	h.post(deleteKartPath, map[string]any{"itemId": 837, "quantity": 2}, header).expect(t, 400, "INVALID_CONFIRMATION")
	h.post(deleteKartPath, map[string]any{"itemId": 837, "quantity": 2, "confirm": "DELETE", "accountId": peer}, header).expect(t, 400, "INVALID_REQUEST")
	remove(0, 1).expect(t, 409, "KART_PROTECTED")
	remove(778, 1).expect(t, 409, "KART_PROTECTED")
	remove(837, 1).expect(t, 409, "GARAGE_CHANGED")
	for _, raw := range []string{
		`{"equipment":{"itemIds":{"3":837}}}`,
		`{"lockedItems":[{"category":3,"itemId":837}]}`,
		`{"myRoom":{"displayKarts":[{"kind":"kart","itemId":837}]}}`,
	} {
		save(raw)
		remove(837, 2).expect(t, 409, "KART_PROTECTED")
	}
	save(`{"favoriteItems":[{"category":3,"itemId":837},{"category":3,"itemId":778}],"garage":{"builds":{"837:1":{},"778:1":{}}},"other":9007199254740993}`)
	remove(837, 2).expect(t, 200, "")
	remove(837, 2).expect(t, 409, "GARAGE_CHANGED")
	raw, _, err := h.api.store.AccountProfile(t.Context(), id)
	if err != nil || !strings.Contains(raw, "837:1") || qty(id) != 1 {
		t.Fatalf("remaining kart lost its build: %s %v", raw, err)
	}
	remove(837, 1).expect(t, 200, "")
	remove(837, 1).expect(t, 409, "GARAGE_CHANGED")
	raw, _, err = h.api.store.AccountProfile(t.Context(), id)
	if err != nil || strings.Contains(raw, "837") || !strings.Contains(raw, "778:1") || !strings.Contains(raw, "9007199254740993") || qty(id) != 0 || qty(peer) != 1 {
		t.Fatalf("unexpected final garage: %s %v", raw, err)
	}
}

func TestRemovalGuardsAndRename(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true})
	u := datatest.Unique()
	user, nick := "u_"+u, "U"+u
	id := h.account(user, nick, password, false)
	token := h.login(user, password)
	header := bearerHeader(token)
	body := map[string]string{"username": user, "password": password, "confirm": "DELETE"}
	h.post(deleteAccountPath, body, nil).expect(t, 401, "LOGIN_REQUIRED")
	for key, value := range map[string]string{"username": nick, "confirm": "delete", "password": "incorrect-password"} {
		orig := body[key]
		body[key] = value
		if key == "password" {
			h.post(deleteAccountPath, body, header).expect(t, 401, "INVALID_CREDENTIALS")
		} else {
			h.post(deleteAccountPath, body, header).expect(t, 400, "INVALID_CONFIRMATION")
		}
		body[key] = orig
	}
	p := cache.Presence{NodeID: "game-1", PlayerID: "rider", Name: nick, AccountID: id}
	c := h.api.cluster
	release, err := c.BeginAccountChange(t.Context(), id)
	if err != nil || release == nil {
		t.Fatalf("begin account change: %v", err)
	}
	if result, err := c.ClaimPresence(t.Context(), p); err != nil || result != cache.AccountOnline {
		t.Fatalf("concurrent admission %v %v", result, err)
	}
	release()
	if result, err := c.ClaimPresence(t.Context(), p); err != nil || result != cache.Claimed {
		t.Fatalf("admission %v %v", result, err)
	}
	rename := func() response {
		return h.post("/multiplayer/auth/nickname", map[string]string{"nickname": "V" + u}, header)
	}
	removeKart := map[string]any{"itemId": 837, "quantity": 1, "confirm": "DELETE"}
	rename().expect(t, 409, "ACCOUNT_IN_USE")
	h.post(deleteAccountPath, body, header).expect(t, 409, "ACCOUNT_IN_USE")
	h.post(deleteKartPath, removeKart, header).expect(t, 409, "ACCOUNT_IN_USE")
	if err := c.ReleasePresence(t.Context(), p); err != nil {
		t.Fatal(err)
	}
	rename().expect(t, 200, "")
	if h.summary(token).Account.Nickname != "V"+u {
		t.Fatal("stale nickname")
	}
	datatest.Exec(t, h.db, "DELETE FROM sessions WHERE account_id=?", id)
	rename().expect(t, 401, "LOGIN_REQUIRED")
	h.post(deleteAccountPath, body, header).expect(t, 401, "LOGIN_REQUIRED")
	h.post(deleteKartPath, removeKart, header).expect(t, 401, "LOGIN_REQUIRED")
}

func TestRemovalAccountAndSharedHistory(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true})
	u := datatest.Unique()
	user, nick := "u_"+u, "U"+u
	id := h.account(user, nick, password, false)
	peer := h.account("p_"+u, "P"+u, password, false)
	admin := h.account("a_"+u, "A"+u, password, true)
	deleteBody := func(name string) map[string]string {
		return map[string]string{"username": name, "password": password, "confirm": "DELETE"}
	}
	h.post(deleteAccountPath, deleteBody("a_"+u), bearerHeader(h.login("a_"+u, password))).expect(t, 403, "ACCOUNT_PROTECTED")
	if h.count("SELECT admin FROM accounts WHERE id=?", admin) != 1 {
		t.Fatal("admin was changed")
	}
	token := h.login(user, password)
	header := bearerHeader(token)
	h.openMessenger(token)
	remove := func() response { return h.post(deleteAccountPath, deleteBody(user), header) }
	datatest.Exec(t, h.db, "INSERT INTO rider_couples(account_id,partner_id,since_at) VALUES(?,?,0),(?,?,0)", id, peer, peer, id)
	remove().expect(t, 409, "ACCOUNT_LINKED")
	datatest.Exec(t, h.db, "DELETE FROM rider_couples WHERE account_id IN (?,?)", id, peer)
	datatest.Exec(t, h.db, "INSERT INTO friendships(account_id,friend_id,created_at) VALUES(?,?,0),(?,?,0)", id, peer, peer, id)
	now := time.Now().UnixMilli()
	if _, _, err := h.api.store.SendPrivateMessage(t.Context(), store.PrivateMessage{From: id, To: peer, Text: "history", ClientID: "history-" + u, SentAt: now}); err != nil {
		t.Fatal(err)
	}
	invite := h.invite()
	datatest.Exec(t, h.db, "UPDATE invites SET used_by=? WHERE code_hash=?", id, digest(invite))
	h.setWallet(id, store.Wallet{Lucci: 999})
	h.setWallet(peer, store.Wallet{Lucci: 10})
	datatest.Exec(t, h.db, "INSERT INTO account_profiles(account_id,json,updated_at) VALUES(?,'{}',1)", id)
	datatest.Exec(t, h.db, "INSERT INTO tier_scores(account_id,season_id,mp,updated_at) VALUES(?,1,1500,1)", id)
	datatest.Exec(t, h.db, "INSERT INTO contest_best(week_id,account_id,track_id,kart_id,elapsed_ms,points,crashes,boosters,updated_at,season_id) VALUES(1,?,'test',1,1,1,1,1,1,1)", id)
	datatest.Exec(t, h.db, "INSERT INTO contest_standings (season_id,week_id,account_id,points,elapsed_ms,updated_at) VALUES (1,1,?,10,1,1)", id)
	datatest.Exec(t, h.db, "INSERT INTO season_jackpot(event_id,draw_at,account_id,ticket) VALUES(1,1,?,1)", id)
	remove().expect(t, 200, "")
	h.get("/api/account", header).expect(t, 401, "LOGIN_REQUIRED")
	h.post("/multiplayer/auth/login", map[string]string{"username": user, "password": password}, nil).expect(t, 401, "INVALID_CREDENTIALS")
	if _, found, err := h.api.store.AccountByID(t.Context(), id); err != nil || found {
		t.Fatalf("identity still active: %v", err)
	}
	var alias, label string
	if err := h.db.QueryRow("SELECT username,nickname FROM accounts WHERE id=?", id).Scan(&alias, &label); err != nil || validUsername(&alias) || validName(&label, 18) {
		t.Fatalf("unsafe deleted identity: %v", err)
	}
	if _, found, err := h.api.store.StatsByNickname(t.Context(), label); err != nil || found {
		t.Fatalf("deleted profile in player stats: %v", err)
	}
	if _, found, err := h.api.store.RiderCardByNickname(t.Context(), label, now); err != nil || found {
		t.Fatalf("deleted profile in rider cards: %v", err)
	}
	if err := h.api.store.SaveAccountProfile(t.Context(), id, "{}", now); err == nil {
		t.Fatal("late profile write succeeded")
	}
	h.settle(raceWithRewards("late-"+u, now, contract.RaceReward{PlayerID: "rider", AccountID: id, Exp: 5, Lucci: 10}, contract.RaceReward{PlayerID: "peer", AccountID: peer, Exp: 5, Lucci: 10}))
	for _, table := range []string{"sessions", "wallets", "account_profiles", "account_progress", "private_conversations", "player_stats", "login_records", "inventory_items", "contest_best", "contest_standings", "tier_scores", "season_jackpot"} {
		if h.count("SELECT COUNT(*) FROM "+table+" WHERE account_id=?", id) != 0 {
			t.Errorf("private %s data survived deletion", table)
		}
	}
	if h.count("SELECT COUNT(*) FROM friendships WHERE account_id=? OR friend_id=?", id, id) != 0 ||
		h.count("SELECT COUNT(*) FROM private_messages WHERE sender_id=?", id) != 1 ||
		h.count("SELECT COUNT(*) FROM private_conversations WHERE account_id=?", peer) != 1 ||
		h.count("SELECT COUNT(*) FROM invites WHERE used_by=?", id) != 1 ||
		h.count("SELECT lucci FROM wallets WHERE account_id=?", peer) != 20 {
		t.Fatal("shared history or peer account changed")
	}
	newID, _ := h.register(user, nick)
	if newID == id {
		t.Fatal("new owner inherited account")
	}
}

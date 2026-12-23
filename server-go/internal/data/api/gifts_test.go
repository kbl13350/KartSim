package api

import (
	"fmt"
	"strings"
	"testing"
	"time"

	"kartsim/internal/data/datatest"
	"kartsim/internal/data/store"
)

func TestShopGiftHTTP(t *testing.T) {
	clock := newFakeClock(time.Date(2026, 12, 25, 15, 58, 0, 0, time.UTC))
	h := newHarness(t, harnessOptions{mysql: true, now: clock.now})
	aid, a, at := h.messengerUser()
	bid, b, bt := h.messengerUser()
	if len(a) > 12 || len(b) > 12 {
		t.Fatal("fixture nickname too long")
	}
	h.setWallet(aid, store.Wallet{Coupon: 36})
	_, admin := h.adminUser()
	auth := bearerHeader(at)
	username := "mu_" + a[2:]
	grant := map[string]any{"currency": "coupon", "username": username, "requestId": uuid(), "note": "圣诞活动", "amount": 20, "activityDays": 1}
	for range 2 {
		h.post("/api/admin/grant", grant, bearerHeader(admin)).expect(t, 200, "")
	}
	grant["activityDays"] = 2
	h.post("/api/admin/grant", grant, bearerHeader(admin)).expect(t, 409, "REQUEST_ID_CONFLICT")
	grant["currency"] = "lucci"
	h.post("/api/admin/grant", grant, bearerHeader(admin)).expect(t, 400, "INVALID_GRANT")
	const path = "/api/shop/gifts"
	h.get(path, nil).expect(t, 401, "LOGIN_REQUIRED")
	body := map[string]any{"offerId": "s4567", "requestId": uuid(), "recipient": a, "message": "圣诞快乐", "expectedPrice": 20}
	send := func() response { return h.post(path+"/send", body, auth) }
	send().expect(t, 409, "SELF_GIFT")
	body["recipient"] = b
	body["message"] = strings.Repeat("福", 17)
	send().expect(t, 400, "INVALID_REQUEST")
	body["message"] = "圣诞快乐"
	body["expectedPrice"] = 21
	send().expect(t, 409, "PRICE_CHANGED")
	body["expectedPrice"] = 20
	var result struct {
		Gift    store.Gift
		Summary summaryJSON
	}
	for range 2 {
		send().expect(t, 200, "").json(t, &result)
		if result.Gift.ID == 0 || result.Summary.Batteries.Activity != 20 || result.Summary.Batteries.Paid != 16 || result.Summary.Wallet.Coupon != 36 {
			t.Fatal(result)
		}
	}
	body["requestId"] = uuid()
	send().expect(t, 409, "PAID_BATTERY_REQUIRED")
	checkNotice := func(token string, want bool) {
		var body struct{ Notices []noticeJSON }
		h.get("/api/notices", bearerHeader(token)).expect(t, 200, "").json(t, &body)
		got := false
		for _, n := range body.Notices {
			if n.Kind == "giftBox" {
				got = true
			}
		}
		if got != want {
			t.Fatalf("gift notice %+v", body.Notices)
		}
	}
	checkNotice(at, false)
	checkNotice(bt, true)
	var box store.GiftBox
	h.get(path+"?page=1", bearerHeader(bt)).expect(t, 200, "").json(t, &box)
	if len(box.Incoming) != 1 || box.Incoming[0].ID != result.Gift.ID || box.Incoming[0].Message != "圣诞快乐" {
		t.Fatal(box)
	}
	act := func(token, action string) response {
		return h.post(path+"/resolve", map[string]any{"id": result.Gift.ID, "action": action}, bearerHeader(token))
	}
	act(at, "receive").expect(t, 404, "GIFT_NOT_FOUND")
	act(bt, "invalid").expect(t, 400, "INVALID_REQUEST")
	for range 2 {
		act(bt, "receive").expect(t, 200, "")
	}
	if h.count("SELECT quantity FROM inventory_items WHERE account_id=? AND category=9 AND item_id=1", bid) != 50 {
		t.Fatal("gift not granted once")
	}
	h.get(path, bearerHeader(bt)).expect(t, 200, "").json(t, &box)
	if box.Total != 0 || len(box.History) != 1 {
		t.Fatalf("history %+v", box)
	}
	act(bt, "hide").expect(t, 200, "")
	checkNotice(bt, false)
	clock.advance(3 * time.Minute)
	var after summaryJSON
	h.get("/api/account", auth).expect(t, 200, "").json(t, &after)
	if after.Wallet.Coupon != 16 || after.Batteries.Paid != 16 || after.Batteries.Activity != 0 {
		t.Fatal(after)
	}
}

func TestShopGiftPagination(t *testing.T) {
	h := newHarness(t, harnessOptions{mysql: true})
	from, nick, token := h.messengerUser()
	to, _, recipient := h.messengerUser()
	for i := 1; i <= 13; i++ {
		datatest.Exec(t, h.db, `INSERT INTO shop_gifts(request_id,sender_id,sender_name,recipient_id,recipient_name,message,offer_id,price,category,item_id,item_name,count,days,created_at,state)
   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending')`, uuid(), from, nick, to, "user", fmt.Sprint(i), "s4567", 20, 9, 1, "气球", 50, 0, i)
	}
	list := func(token string, page int) store.GiftBox {
		var b store.GiftBox
		h.get(fmt.Sprintf("/api/shop/gifts?page=%d", page), bearerHeader(token)).expect(t, 200, "").json(t, &b)
		return b
	}
	if b := list(token, 0); b.Total != 0 {
		t.Fatal(b)
	}
	if b := list(recipient, 0); len(b.Incoming) != 8 || b.Incoming[0].Message != "13" {
		t.Fatal(b)
	}
	if b := list(recipient, 99); b.Page != 1 || len(b.Incoming) != 5 || b.Incoming[4].Message != "1" {
		t.Fatal(b)
	}
	datatest.Exec(t, h.db, "UPDATE shop_gifts SET state='received',resolved_at=14-created_at WHERE recipient_id=?", to)
	if b := list(recipient, 0); len(b.History) != 10 || b.History[0].Message != "1" || b.History[9].Message != "10" {
		t.Fatal(b)
	}
}

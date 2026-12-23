package store_test

import (
	"context"
	"sync"
	"testing"
	"time"

	"kartsim/internal/data/datatest"
	"kartsim/internal/data/economy"
	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
)

func TestBatteryPriorityExpiryAndPaidGifts(t *testing.T) {
	db := datatest.MySQL(t)
	ctx := context.Background()
	st := newGrantlessStore(db)
	ids, names := messengerAccounts(t, db, 3)
	id := ids[0]
	at := time.Date(2026, 12, 30, 15, 59, 10, 0, time.UTC).UnixMilli()
	tomorrow := season.DayStart(at, 0) + season.Day
	cat, err := economy.Default()
	if err != nil {
		t.Fatal(err)
	}
	balloon, offer, ok := cat.Catalog.OfferByID("s4567")
	if !ok || offer.Price != 20 || offer.Count != 50 {
		t.Fatal(offer)
	}
	grant := func(n, days int, amount int64) error {
		_, err := st.AdminGrant(ctx, store.Grant{AccountID: id, Admin: "test", RequestID: seasonID(n), Now: at, Amount: amount, Currency: "coupon", ActivityDays: days, Note: "test"})
		return err
	}
	check := func(now, paid, activity, first, count int64) {
		t.Helper()
		summary, found, err := st.AccountSummary(ctx, id, now)
		b := summary.Batteries
		if err != nil || !found || b.Paid != paid || b.Activity != activity || b.Expiring != count || b.ExpiresAt != first || summary.Wallet.Coupon != paid+activity {
			t.Fatalf("summary %+v %v", summary, err)
		}
	}
	// No migration of the 45 paid batteries in an existing account.
	datatest.Exec(t, db, "INSERT INTO wallets(account_id,coupon,lucci,koin,updated_at) VALUES(?,45,0,0,0)", id)
	check(at, 45, 0, 0, 0)
	for range 2 {
		if grant(1, 3, 24) != nil || grant(2, 1, 11) != nil || grant(3, 1, 12) != nil {
			t.Fatal("grant")
		}
	}
	expectCode(t, grant(1, 0, 24), "REQUEST_ID_CONFLICT")
	check(at, 45, 47, tomorrow, 23)
	p := store.Purchase{AccountID: id, RequestID: seasonID(4), Item: balloon, Offer: offer, Now: at}
	for range 2 {
		result, err := st.Purchase(ctx, p)
		if err != nil || result.Batteries.Activity != 27 || result.Batteries.Paid != 45 {
			t.Fatal(result, err)
		}
	}
	check(at, 45, 27, tomorrow, 3)
	send := store.SendGift{Sender: store.Account{ID: id, Nickname: names[0]}, Recipient: names[1], RequestID: seasonID(5), Message: "圣诞快乐", Item: balloon, Offer: offer, ExpectedPrice: offer.Price, Now: at}
	var wg sync.WaitGroup
	parallel := func(f func() error) {
		for range 6 {
			wg.Add(1)
			go func() {
				defer wg.Done()
				if err := f(); err != nil {
					t.Error(err)
				}
			}()
		}
		wg.Wait()
	}
	parallel(func() error { _, err := st.SendShopGift(ctx, send); return err })
	check(at, 25, 27, tomorrow, 3)
	box, err := st.ShopGifts(ctx, ids[1], 0)
	if err != nil || box.Total != 1 || box.Incoming[0].Message != send.Message {
		t.Fatal(box, err)
	}
	key := box.Incoming[0].ID
	send.Recipient = names[2]
	_, err = st.SendShopGift(ctx, send)
	expectCode(t, err, "REQUEST_ID_CONFLICT")
	expectCode(t, st.ResolveShopGift(ctx, ids[2], key, "receive", at), "GIFT_NOT_FOUND")
	parallel(func() error { return st.ResolveShopGift(ctx, ids[1], key, "receive", at) })
	expectCode(t, st.ResolveShopGift(ctx, ids[1], key, "drop", at), "GIFT_RESOLVED")
	if row := inventoryRow(t, db, ids[1], 9, 1); row.quantity != 50 || row.source != "gift" {
		t.Fatal(row)
	}
	box, err = st.ShopGifts(ctx, ids[1], 99)
	if err != nil || box.Total != 0 || len(box.History) != 1 || box.History[0].ResolvedAt != at {
		t.Fatal(box, err)
	}
	if err := st.ResolveShopGift(ctx, ids[1], key, "hide", at); err != nil {
		t.Fatal(err)
	}
	box, err = st.ShopGifts(ctx, ids[1], 0)
	if err != nil || len(box.History) != 0 {
		t.Fatal(box, err)
	}
	send.RequestID = seasonID(6)
	if _, err := st.SendShopGift(ctx, send); err != nil {
		t.Fatal(err)
	}
	send.RequestID = seasonID(7)
	_, err = st.SendShopGift(ctx, send)
	expectCode(t, err, "PAID_BATTERY_REQUIRED")
	check(tomorrow-1, 5, 27, tomorrow, 3)
	parallel(func() error { _, _, err := st.AccountSummary(ctx, id, tomorrow); return err })
	check(tomorrow, 5, 24, tomorrow+2*season.Day, 24)
	check(tomorrow+2*season.Day, 5, 0, 0, 0)
	var debits, expired int
	if err := db.QueryRow("SELECT COUNT(*),SUM(-activity_delta) FROM wallet_ledger WHERE account_id=? AND reason='batteryexpire'", id).Scan(&debits, &expired); err != nil || debits != 2 || expired != 27 {
		t.Fatal(debits, expired, err)
	}
}

func TestGiftsDropDuplicateBlockAndRental(t *testing.T) {
	db := datatest.MySQL(t)
	ctx := context.Background()
	st := newGrantlessStore(db)
	ids, names := messengerAccounts(t, db, 2)
	data, _ := economy.Default()
	item, offer, _ := data.Catalog.OfferByID("s18")
	send := store.SendGift{Sender: store.Account{ID: ids[0], Nickname: names[0]}, Recipient: names[1], Item: item, Offer: offer, Now: 12340000000, ExpectedPrice: offer.Price}
	if _, err := st.AdminGrant(ctx, store.Grant{AccountID: ids[0], Admin: "test", RequestID: seasonID(1), Amount: 280, Currency: "coupon", Now: send.Now}); err != nil {
		t.Fatal(err)
	}
	deliver := func(n int) store.Gift {
		send.RequestID = seasonID(n)
		g, err := st.SendShopGift(ctx, send)
		if err != nil {
			t.Fatal(err)
		}
		return g
	}
	first := deliver(2)
	send.RequestID = seasonID(3)
	_, err := st.SendShopGift(ctx, send)
	expectCode(t, err, "DUPLICATE_GIFT")
	resolve := func(g store.Gift, action string) error {
		return st.ResolveShopGift(ctx, ids[1], g.ID, action, send.Now+season.Day)
	}
	if err := resolve(first, "drop"); err != nil {
		t.Fatal(err)
	}
	expectCode(t, resolve(first, "receive"), "GIFT_RESOLVED")
	if inventoryRow(t, db, ids[1], 1, 1).found {
		t.Fatal("dropped gift claimed")
	}
	rent := deliver(3)
	if err := resolve(rent, "receive"); err != nil {
		t.Fatal(err)
	}
	if row := inventoryRow(t, db, ids[1], 1, 1); row.expires.Int64 != send.Now+2*season.Day {
		t.Fatal(row)
	}
	if _, err := st.AddBlock(ctx, ids[1], ids[0], send.Now); err != nil {
		t.Fatal(err)
	}
	send.RequestID = seasonID(4)
	_, err = st.SendShopGift(ctx, send)
	expectCode(t, err, "BLOCKED_TARGET")
}

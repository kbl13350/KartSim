package store_test

import (
	"context"
	"fmt"
	"slices"
	"sync"
	"testing"
	"time"

	"kartsim/internal/data/datatest"
	"kartsim/internal/data/economy"
	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
)

func TestGarageDisassemblyAndExchange(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	now := time.Date(2026, 12, 26, 10, 0, 0, 0, time.UTC).UnixMilli()
	giveItems(t, db, id, map[[2]int]int{{3, 1644}: 1, {3, 1645}: 1, {3, 1370}: 1, {3, 1359}: 1, {3, 1431}: 1, {3, 1472}: 1, {3, 1518}: 1, {3, 1636}: 1, {77, 2}: 2, {63, 24001}: 3, {67, 2}: 70})
	datatest.Exec(t, db, `UPDATE inventory_items SET expires_at=? WHERE account_id=? AND item_id=1431`, now+5000, id)
	datatest.Exec(t, db, `INSERT INTO account_expedition(account_id,state_json,updated_at) VALUES(?,?,?)`, id, fmt.Sprintf(`{"slots":[{"started":1,"ends":%d,"crew":[{"kart":1636}]}]}`, now+100), now)
	profile := `{"equipment":{"itemIds":{"3":1644}},"lockedItems":[{"category":3,"itemId":1472}],"myRoom":{"displayKarts":[{"kind":"kart","itemId":1518}]}}`
	if err := st.SaveAccountProfile(ctx, id, profile, now); err != nil {
		t.Fatal(err)
	}
	datatest.Exec(t, db, `INSERT INTO season_accounts(account_id,season_id,state_json,updated_at) VALUES(?,?,?,?)`, id, 61, fmt.Sprintf(`{"returnAt":%d,"wishes":{"day":%d,"cards":[{"id":46},{"id":48}]}}`, now, season.DayStart(now, 6)), now)
	list, err := st.GarageInventory(ctx, id, now)
	if err != nil || len(list.Items) != 4 || list.Pieces[8] != 70 {
		t.Fatal(list, err)
	}
	scrap := func(i int, items ...store.GarageChoice) store.SeasonAction {
		return store.SeasonAction{Action: "disassemble", RequestID: seasonID(i), Scrap: items}
	}
	target := store.GarageChoice{Category: 3, ItemID: 1645, Count: 1}
	for i, banned := range []int{1644, 1359, 1431, 1472, 1518, 1636} {
		_, err = st.SeasonAction(ctx, id, now, scrap(10+i, target, store.GarageChoice{Category: 3, ItemID: banned, Count: 1}))
		expectCode(t, err, "GARAGE_CHANGED")
	}
	_, err = st.SeasonAction(ctx, id, now, scrap(2, target, target))
	expectCode(t, err, "INVALID_SEASON_ACTION")
	if inventoryRow(t, db, id, 3, 1645).quantity != 1 {
		t.Fatal("partial scrap")
	}
	var wg sync.WaitGroup
	got := make([]store.SeasonResult, 4)
	for i := range got {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			out, err := st.SeasonAction(ctx, id, now, scrap(23, target))
			if err != nil {
				t.Error(err)
			}
			got[i] = out
		}(i)
	}
	wg.Wait()
	for _, out := range got {
		if len(out.Components) != 1 || !slices.Equal(out.Components, got[0].Components) || out.Components[0].Engine != 9 || out.Components[0].Quality != 3 {
			t.Fatal(out)
		}
	}
	if inventoryRow(t, db, id, 3, 1645).quantity != 0 {
		t.Fatal("scrapped kart")
	}
	if err = st.SaveAccountProfile(ctx, id, `{"equipment":{"itemIds":{"3":1645}}}`, now); err != store.ErrGarageOwnership {
		t.Fatal(err)
	}
	if err = st.SaveAccountProfile(ctx, id, `{"equipment":{"itemIds":{"3":1645}},"garage":"legacy"}`, now); err != store.ErrGarageOwnership {
		t.Fatalf("old profile skipped ownership check: %v", err)
	}
	parts := scrap(24, store.GarageChoice{Category: 63, ItemID: 24001, Count: 3}, store.GarageChoice{Category: 77, ItemID: 2, Count: 1})
	out, err := st.SeasonAction(ctx, id, now, parts)
	if err != nil || len(out.Components) != 2 || out.Components[0].Count != 30 || out.Components[1].Count != 100 {
		t.Fatal(err, out)
	}
	if inventoryRow(t, db, id, 67, 3).quantity != 100 || inventoryRow(t, db, id, 77, 2).quantity != 1 {
		t.Fatal("fragments")
	}
	_, err = st.SeasonAction(ctx, id, now, scrap(23, parts.Scrap[1]))
	expectCode(t, err, "REQUEST_ID_CONFLICT")
	_, err = st.SeasonAction(ctx, id, now, scrap(25, parts.Scrap[1]))
	expectCode(t, err, "GARAGE_CHANGED")
	exchange := store.SeasonAction{RequestID: seasonID(26), Action: "pieceExchange", Index: 8, Stock: 4, Price: 100}
	out, err = st.SeasonAction(ctx, id, now, exchange)
	if err != nil || out.Components[0].Engine != 8 || out.Components[0].Quality != 4 || inventoryRow(t, db, id, 67, 2).quantity != 0 {
		t.Fatal(out, err)
	}
	view, err := st.SeasonView(ctx, id, now)
	if err != nil || view.Tasks[46] != 1 || view.Tasks[48] != 1 {
		t.Fatal(err, view.State.Wishes)
	}
	datatest.Exec(t, db, "UPDATE wallets SET coupon=1000 WHERE account_id=?", id)
	data, _ := economy.Default()
	kart, _ := data.Catalog.ItemByKey(3, 1645)
	purchase, err := st.Purchase(ctx, store.Purchase{AccountID: id, RequestID: seasonID(27), Item: kart, Offer: kart.Offers[0], Now: now + 1})
	if err != nil || purchase.Item.ExpiresAt == nil || purchase.Item.Quantity != 1 {
		t.Fatal(purchase, err)
	}
}
func TestGarageProfileChangesAreBoundToEquippedKart(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	now := time.Date(2026, 12, 26, 10, 0, 0, 0, time.UTC).UnixMilli()
	giveItems(t, db, id, map[[2]int]int{{3, 1644}: 1})
	datatest.Exec(t, db, `INSERT INTO season_accounts(account_id,season_id,state_json,updated_at) VALUES(?,?,?,?)`, id, 61, fmt.Sprintf(`{"returnAt":%d,"wishes":{"day":%d,"cards":[{"id":44},{"id":45},{"id":49}]}}`, now, season.DayStart(now, 6)), now)
	save := func(s string, goals int) {
		t.Helper()
		if err := st.SaveAccountProfile(ctx, id, `{"equipment":{"itemIds":{"3":1644}},"garage":{"version":1,"builds":{"1644:0":`+s+`}}}`, now); err != nil {
			t.Fatal(err)
		}
		v, err := st.SeasonView(ctx, id, now)
		if err != nil || v.State.Wishes.Total != goals {
			t.Fatal(err, v.State.Wishes)
		}
	}
	save(`{"engine":{"family":"xun","slot":"wheel","grade":2,"itemId":1,"value":201},"cosmetics":{"family":"classic","tailLamp":1},"progression":{"kind":"xun","level":9}}`, 0)
	base := `{"engine":{"family":"xun","slot":"engine","grade":4,"itemId":2,"value":203}}`
	save(base, 1)
	save(base, 1)
	save(`{"cosmetics":{"family":"xun","tailLamp":2}}`, 2)
	save(`{"progression":{"kind":"xun","level":1,"skills":[{"id":1},{"id":4},{"id":7}]}}`, 3)
}

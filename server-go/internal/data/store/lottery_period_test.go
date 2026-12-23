package store_test

import (
	"context"
	"fmt"
	"sync"
	"testing"
	"time"

	"kartsim/internal/data/datatest"
	"kartsim/internal/data/lottery"
	"kartsim/internal/data/store"
)

type zeroDraw struct{}

func (zeroDraw) Int64N(int64) int64 { return 0 }

func TestSeasonDraws(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	data, err := lottery.Default()
	if err != nil {
		t.Fatal(err)
	}
	box, _ := data.Lottery(1255)
	if len(box.Windows) != 15 {
		t.Fatalf("windows %d", len(box.Windows))
	}
	at := time.Date(2026, 12, 24, 11, 0, 0, 0, time.UTC).UnixMilli()
	for day := range 7 {
		start := at + int64(day)*dayMs
		for _, tt := range []struct {
			delta int64
			want  int
		}{{-1, 0}, {0, 8}, {10800999, 8}, {10801000, 0}} {
			w := box.WindowAt(start + tt.delta)
			if w == nil || len(w.Limited) != tt.want {
				t.Fatalf("day %d delta %d: %+v", day, tt.delta, w)
			}
		}
	}
	if box.WindowAt(at-14*3600000) != nil {
		t.Fatal("premature opening")
	}
	first := box.WindowAt(at).Limited[0]
	// Simultaneous use via both interfaces shares the same global cap.
	if _, err = db.Exec("DELETE FROM lottery_quota WHERE lottery_id=1255 AND window_start=?", at); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { db.Exec("DELETE FROM lottery_quota WHERE lottery_id=1255 AND window_start=?", at) })
	ids, _ := messengerAccounts(t, db, first.Count+3)
	for _, id := range ids {
		giveItems(t, db, id, map[[2]int]int{{24, 1255}: 1})
	}
	results := make([]int, len(ids))
	var wg sync.WaitGroup
	for i, id := range ids {
		wg.Add(1)
		go func() {
			defer wg.Done()
			req := fmt.Sprintf("00000000-0000-4000-8000-%012d", i+1)
			for range 2 {
				if i%2 == 0 {
					r, err := st.OpenBox(ctx, data, id, 1255, req, at, func(n int) int { return 0 })
					if err != nil {
						t.Error(err)
						return
					}
					results[i] = r.StockID
				} else {
					r, err := st.Gacha(ctx, store.GachaDraw{AccountID: id, RequestID: req, Count: 1, Data: data, Lottery: box, Rand: zeroDraw{}, Now: at})
					if err != nil || len(r.Draws) != 1 {
						t.Errorf("draw %+v %v", r, err)
						return
					}
					results[i] = r.Draws[0].Stocks[0]
				}
			}
		}()
	}
	wg.Wait()
	n := 0
	for i, stock := range results {
		if stock == first.StockID {
			n++
		} else if stock != 32734 {
			t.Errorf("unexpected fallback %d", stock)
		}
		if inventoryRow(t, db, ids[i], 24, 1255).quantity != 0 {
			t.Fatal("box not consumed")
		}
	}
	usage, err := st.LotteryUsage(ctx, 1255, at)
	if err != nil || n != first.Count || usage[first.StockID] != n {
		t.Fatalf("limited %d usage %v error %v", n, usage, err)
	}
}

func TestSharedMileage(t *testing.T) {
	db := datatest.MySQL(t)
	st := newGrantlessStore(db)
	ctx := context.Background()
	data, err := lottery.Default()
	if err != nil {
		t.Fatal(err)
	}
	box, _ := data.Lottery(1256)
	at := time.Date(2026, 12, 24, 11, 0, 0, 0, time.UTC).UnixMilli()
	ids, _ := messengerAccounts(t, db, 1)
	id := ids[0]
	giveItems(t, db, id, map[[2]int]int{{24, 1256}: 2})
	counter := store.MileageCounter(1256)
	datatest.Exec(t, db, "INSERT INTO lottery_counters(account_id,counter,value,updated_at) VALUES(?,?,999,?)", id, counter, at)
	for range 2 {
		result, err := st.OpenBox(ctx, data, id, 1256, "00000000-0000-4000-8000-000000000040", at, func(n int) int { return 0 })
		if err != nil || len(result.Prizes) != 1 || result.Prizes[0].Stocks[0] != 32951 {
			t.Fatalf("first prize %+v %v", result, err)
		}
	}
	datatest.Exec(t, db, "UPDATE lottery_counters SET value=1799 WHERE account_id=? AND counter=? AND value=1000", id, counter)
	result, err := st.Gacha(ctx, store.GachaDraw{AccountID: id, RequestID: "00000000-0000-4000-8000-000000000041", Count: 1, Data: data, Lottery: box, Rand: &picks{t, []int64{2}}, Now: at})
	if err != nil || len(result.Prizes) != 1 || result.Prizes[0].Stocks[0] != 32950 || result.Counters[counter] != 0 {
		t.Fatalf("second prize %+v %v", result, err)
	}
	for _, item := range []int{897, 898} {
		if inventoryRow(t, db, id, 34, item).quantity != 1 {
			t.Fatalf("wrong count for %d", item)
		}
	}
}

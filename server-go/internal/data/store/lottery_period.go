package store

import (
	"context"
	"strconv"

	"kartsim/internal/data/lottery"
)

// The limited draw replaces the ordinary stock on a hit. Misses, exhausted
// stock and already-owned permanent prizes fall through to the ordinary set.
// The conditional reservation participates in the account transaction.
func (t *lotteryTx) limited(box *lottery.Lottery, rng lottery.Rand) (*lottery.Stock, error) {
	w := box.WindowAt(t.l.now)
	r := w.Pick(rng)
	if r == nil {
		return nil, nil
	}
	stock, _ := t.data.StockByID(r.StockID)
	if owned, err := t.ownedPermanently(stock.Items); err != nil || owned != nil {
		return nil, err
	}
	if _, err := t.l.tx.ExecContext(t.l.ctx, `INSERT INTO lottery_quota(lottery_id,window_start,stock_id,used)
  VALUES(?,?,?,0) ON DUPLICATE KEY UPDATE used=used`, box.ItemID, w.From(), r.StockID); err != nil {
		return nil, err
	}
	result, err := t.l.tx.ExecContext(t.l.ctx, `UPDATE lottery_quota SET used=used+1
  WHERE lottery_id=? AND window_start=? AND stock_id=? AND used<?`, box.ItemID, w.From(), r.StockID, r.Count)
	if err != nil {
		return nil, err
	}
	n, err := result.RowsAffected()
	if err != nil || n != 1 {
		return nil, err
	}
	return stock, nil
}

func (s *Store) LotteryUsage(ctx context.Context, itemID int, window int64) (map[int]int, error) {
	rows, err := s.db.QueryContext(ctx, "SELECT stock_id, used FROM lottery_quota WHERE lottery_id=? AND window_start=?", itemID, window)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := map[int]int{}
	for rows.Next() {
		var id, used int
		if err := rows.Scan(&id, &used); err != nil {
			return nil, err
		}
		out[id] = used
	}
	return out, rows.Err()
}

func (t *lotteryTx) advanceMileage(mileage *lottery.Mileage, ref string) ([]Draw, error) {
	name := MileageCounter(mileage.ItemID)
	points, err := t.counter(name)
	if err != nil {
		return nil, err
	}
	points++
	var prizes []Draw
	for index, prize := range mileage.Prizes {
		if int64(prize.Points) != points {
			continue
		}
		stock, _ := t.data.StockByID(prize.StockID)
		items, err := t.grant(stock, SourceLottery, ReasonLottery, ref+":prize"+strconv.Itoa(index))
		if err != nil {
			return nil, err
		}
		prizes = append(prizes, Draw{Stocks: []int{prize.StockID}, Items: items})
	}
	if points >= int64(mileage.Prizes[len(mileage.Prizes)-1].Points) {
		points = 0
	}
	return prizes, t.setCounter(name, points)
}

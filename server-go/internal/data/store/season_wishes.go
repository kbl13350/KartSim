package store

import (
	"fmt"
	"hash/fnv"
	"strconv"

	"kartsim/internal/data/lottery"
	"kartsim/internal/data/season"
)

// Each card has its own progress. A switch resets just that card. A completed
// multiple-choice card waits for the user's selection until the next 06:00.
type wishCard struct {
	ID       int   `json:"id"`
	Progress int64 `json:"progress"`
	Complete bool  `json:"complete"`
	Stock    int   `json:"stock"`
}
type wishState struct {
	Day     int64      `json:"day"`
	Changed int        `json:"changed"`
	Total   int        `json:"total"`
	Cards   []wishCard `json:"cards"`
}

func wishTask(id int) *season.Task {
	for i := range season.Data.Tasks {
		q := &season.Data.Tasks[i]
		if q.Group == "return" && q.ID == id {
			return q
		}
	}
	return nil
}

func (t *seasonTx) nextWish(slot int) (wishCard, error) {
	w := &t.state.Wishes
	// The client provides two difficulty bands and three slots. Rotate the
	// actual offer order per account and date, keeping the deal stable on retry.
	difficulty := 1
	if slot == 2 {
		difficulty = 2
	}
	candidates := []int{}
outer:
	for _, q := range season.Data.Tasks {
		if q.Group != "return" || q.Difficulty != difficulty || !q.Active(t.now) || (!q.Retry && t.state.Claimed["wish."+strconv.Itoa(q.ID)]) {
			continue
		}
		for _, current := range w.Cards {
			if current.ID == q.ID {
				continue outer
			}
		}
		candidates = append(candidates, q.ID)
	}
	if len(candidates) == 0 {
		return wishCard{}, errSeasonLimit
	}
	hash := fnv.New32a()
	fmt.Fprintf(hash, "%s/%d/%d/%d", t.id, w.Day, slot, w.Changed)
	return wishCard{ID: candidates[int(hash.Sum32()%uint32(len(candidates)))]}, nil
}

func (t *seasonTx) rollWishes() error {
	s := &t.state
	if s.ReturnAt == 0 || t.now < s.ReturnAt {
		return nil
	}
	w := &s.Wishes
	day := season.DayStart(t.now, 6)
	if day <= w.Day {
		return nil
	}
	for _, card := range w.Cards {
		if !card.Complete || card.Stock > 0 {
			continue
		}
		q := wishTask(card.ID)
		if q == nil || len(q.Stocks) == 0 {
			return errSeasonAction
		}
		if err := t.award("season", "黑妞的心愿", q.Stocks[:1]); err != nil {
			return err
		}
	}
	w.Day = day
	w.Changed = 0
	w.Cards = nil
	if !season.Data.Back.Active(t.now) || s.ReturnDays >= season.Data.Back.Days {
		return nil
	}
	for i := 0; i < 3; i++ {
		c, err := t.nextWish(i)
		if err != nil {
			return err
		}
		w.Cards = append(w.Cards, c)
	}
	s.ReturnDays++
	return nil
}

func (t *seasonTx) finishWish(card *wishCard, q *season.Task) error {
	if card.Complete {
		return errSeasonClaimed
	}
	card.Complete = true
	card.Progress = q.Goal
	t.state.Claimed["wish."+strconv.Itoa(q.ID)] = true
	w := &t.state.Wishes
	w.Total++
	if len(q.Stocks) == 1 {
		card.Stock = q.Stocks[0]
		if err := t.award("season", "黑妞的心愿", q.Stocks); err != nil {
			return err
		}
	}
	for _, stage := range season.Data.Back.Stages {
		if stage.Level == w.Total {
			if err := t.award("season", fmt.Sprintf("达成%d次心愿", w.Total), stage.Stocks); err != nil {
				return err
			}
		}
	}
	return nil
}

func (t *seasonTx) applyWish(q season.Task, e season.Signal) error {
	w := &t.state.Wishes
	for i := range w.Cards {
		card := &w.Cards[i]
		if card.ID != q.ID || card.Complete {
			continue
		}
		if e.Kind == "story" || e.Kind == "friend" {
			key := fmt.Sprintf("wish.%d.%d.%s", w.Day, q.ID, e.Key)
			if e.Key == "" || t.state.Unique[key] {
				continue
			}
			t.state.Unique[key] = true
		}
		card.Progress += q.Gain(e)
		if card.Progress >= q.Goal {
			return t.finishWish(card, &q)
		}
	}
	return nil
}

func (t *seasonTx) wishAction(in SeasonAction, inv *lotteryTx, out *SeasonResult) error {
	if err := t.rollWishes(); err != nil {
		return err
	}
	w := &t.state.Wishes
	if t.state.ReturnAt == 0 || !season.Data.Back.Active(t.now) || in.Key != strconv.FormatInt(w.Day, 10) {
		return errSeasonLocked
	}
	for i := range w.Cards {
		card := &w.Cards[i]
		if card.ID != in.Index {
			continue
		}
		q := wishTask(card.ID)
		if q == nil {
			return errSeasonAction
		}
		if in.Action == "wishClaim" {
			if !card.Complete || card.Stock != 0 {
				return errSeasonLocked
			}
			for _, stock := range q.Stocks {
				if stock != in.Stock {
					continue
				}
				card.Stock = stock
				out.Stocks = []int{stock}
				out.Message = "黑妞的心愿"
				return nil
			}
			return errSeasonAction
		}
		if card.Complete {
			return errSeasonClaimed
		}
		// Require an explicit price on the paid path. Two tabs cannot turn one
		// free change into an unconfirmed spend.
		cost := season.Data.Back.Cost
		price := 0
		if w.Changed > 0 {
			price = cost.Count
		}
		if in.Price != price {
			return errPriceChanged
		}
		if price > 0 {
			if ok, err := inv.consume(lottery.ItemKey{Category: cost.Category, ItemID: cost.ItemID}, price); err != nil {
				return err
			} else if !ok {
				return errNotEnoughItems
			}
		}
		w.Changed++
		if in.Action == "wishComplete" {
			out.Message = "已达成黑妞的心愿"
			return t.finishWish(card, q)
		}
		next, err := t.nextWish(i)
		if err != nil {
			return err
		}
		*card = next
		out.Message = "已变更为其他心愿"
		return nil
	}
	return errSeasonAction
}

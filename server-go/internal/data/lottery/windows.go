package lottery

import "fmt"

// Window is one Beijing-time rewardList. End is inclusive to the second.
type Window struct {
	Start       string          `json:"start,omitempty"`
	End         string          `json:"end,omitempty"`
	Sets        []int           `json:"sets"`
	Limited     []LimitedReward `json:"limited,omitempty"`
	from, until int64
}

type LimitedReward struct {
	StockID int   `json:"stockId"`
	Count   int   `json:"count"`
	Weight  int64 `json:"weight"` // per ten thousand attempts
}

func (d *Data) indexWindows(l *Lottery) error {
	var prev int64
	for i := range l.Windows {
		w := &l.Windows[i]
		if err := validPeriod(w.Start, w.End); err != nil {
			return fmt.Errorf("lottery %d window %d: %w", l.ItemID, i, err)
		}
		w.from, w.until = periodMillis(w.Start, w.End)
		if i > 0 && (prev == 0 || w.from == 0 || prev > w.from) || len(w.Sets) == 0 || i == 0 && w.from != l.from || i == len(l.Windows)-1 && w.until != l.until {
			return fmt.Errorf("lottery %d invalid window %d", l.ItemID, i)
		}
		prev = w.until
		for _, id := range w.Sets {
			if d.sets[id] == nil {
				return fmt.Errorf("lottery %d missing set %d", l.ItemID, id)
			}
		}
		sum := int64(0)
		seen := map[int]bool{}
		for _, r := range w.Limited {
			if len(w.Sets) != 1 || w.from == 0 || w.until == 0 || r.Count < 1 || r.Weight < 1 || r.Weight > 10000 || d.stocks[r.StockID] == nil || seen[r.StockID] {
				return fmt.Errorf("lottery %d invalid limited prize %d", l.ItemID, r.StockID)
			}
			seen[r.StockID] = true
			sum += r.Weight
		}
		if sum > 10000 {
			return fmt.Errorf("lottery %d invalid limited odds", l.ItemID)
		}
	}
	return nil
}

func (l *Lottery) WindowAt(now int64) *Window {
	for i := range l.Windows {
		w := &l.Windows[i]
		if (w.from == 0 || now >= w.from) && (w.until == 0 || now < w.until) {
			return w
		}
	}
	return nil
}

// Legacy single-pool lotteries still follow their administrator's schedule
// in the gacha screen. OpenBox separately checks the original validity dates.
func (l *Lottery) SetsAt(now int64) []int {
	if len(l.Windows) == 0 {
		return l.Sets
	}
	if w := l.WindowAt(now); w != nil {
		return w.Sets
	}
	return nil
}

func (w *Window) From() int64  { return w.from }
func (w *Window) Until() int64 { return w.until }

func (w *Window) Pick(r Rand) *LimitedReward {
	if w == nil || len(w.Limited) == 0 {
		return nil
	}
	n := r.Int64N(10000)
	for i := range w.Limited {
		n -= w.Limited[i].Weight
		if n < 0 {
			return &w.Limited[i]
		}
	}
	return nil
}

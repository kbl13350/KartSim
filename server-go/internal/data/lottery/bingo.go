package lottery

import (
	"fmt"
	"math/bits"
)

const BingoSize = 25
const BingoNumberMax = 50
const BingoFullMask uint32 = 1<<BingoSize - 1

// Bingo contains the current Bingo2 event, exported from the original tables.
// Selection of board numbers and the interpretation of duplicateProbs are
// documented project rules; the original client has no server draw algorithm.
type Bingo struct {
	EventID             int        `json:"eventId"`
	LotteryItemID       int        `json:"lotteryItemId"`
	EventItemID         int        `json:"eventItemId,omitempty"`
	DuplicateProbs      []int      `json:"duplicateProbs"`
	NumberChangeProbs   []int      `json:"numberChangeProbs"`
	NumberChangeEnabled bool       `json:"numberChangeEnabled"`
	Sets                []BingoSet `json:"sets"`
}

type BingoWeight struct {
	StockID int   `json:"stockId"`
	Weight  int64 `json:"weight"`
}

type BingoSet struct {
	ID               int           `json:"id"`
	ReplaceStockID   int           `json:"replaceStockId"`
	CompleteStockIDs []int         `json:"completeStockIds"`
	Level1           []BingoWeight `json:"level1"`
	Level2           []BingoWeight `json:"level2"`
	MileagePoints    int           `json:"mileagePoints"`
}

func (b *Bingo) Set(id int) *BingoSet {
	for i := range b.Sets {
		if b.Sets[i].ID == id {
			return &b.Sets[i]
		}
	}
	return nil
}

func (d *Data) IsBingoItem(itemID int) bool {
	return d.Bingo != nil && (itemID == d.Bingo.LotteryItemID ||
		(d.Bingo.EventItemID != 0 && itemID == d.Bingo.EventItemID))
}

func (b *Bingo) prepare(d *Data) error {
	if b.EventID <= 0 || d.lotteries[b.LotteryItemID] == nil || len(b.Sets) == 0 ||
		(b.EventItemID != 0 && d.lotteries[b.EventItemID] == nil) {
		return fmt.Errorf("invalid event, lottery items or sets")
	}
	for _, probabilities := range [][]int{b.DuplicateProbs, b.NumberChangeProbs} {
		if len(probabilities) != BingoSize {
			return fmt.Errorf("probability table must contain 25 entries")
		}
		for _, p := range probabilities {
			if p < 0 || p > 10000 {
				return fmt.Errorf("probability %d outside 0..10000", p)
			}
		}
	}
	seen := map[int]bool{}
	for _, set := range b.Sets {
		if set.ID <= 0 || seen[set.ID] || set.MileagePoints <= 0 ||
			d.stocks[set.ReplaceStockID] == nil || len(set.CompleteStockIDs) == 0 {
			return fmt.Errorf("invalid bingo set %d", set.ID)
		}
		seen[set.ID] = true
		for _, id := range set.CompleteStockIDs {
			if d.stocks[id] == nil {
				return fmt.Errorf("set %d: missing completion stock %d", set.ID, id)
			}
		}
		for _, pool := range [][]BingoWeight{set.Level1, set.Level2} {
			if len(pool) == 0 {
				return fmt.Errorf("set %d: empty line reward pool", set.ID)
			}
			for _, prize := range pool {
				if prize.Weight <= 0 || prize.Weight > 1_000_000 || d.stocks[prize.StockID] == nil {
					return fmt.Errorf("set %d: invalid line reward %+v", set.ID, prize)
				}
			}
		}
	}
	return nil
}

// BingoLines indexes rows, columns, then the two diagonals, independently of
// the numbers randomly assigned to the cells.
func BingoLines() [12][5]int {
	var lines [12][5]int
	for row := range 5 {
		for col := range 5 {
			lines[row][col] = row*5 + col
			lines[5+col][row] = row*5 + col
		}
		lines[10][row] = row * 6
		lines[11][row] = row*5 + 4 - row
	}
	return lines
}

func BingoCompletedLines(marked uint32) uint32 {
	var completed uint32
	for index, line := range BingoLines() {
		var cells uint32
		for _, cell := range line {
			cells |= 1 << cell
		}
		if marked&cells == cells {
			completed |= 1 << index
		}
	}
	return completed
}

func BingoNumbers(rng Rand) []int {
	pool := make([]int, BingoNumberMax)
	for i := range pool {
		pool[i] = i + 1
	}
	for i := range BingoSize {
		other := i + int(rng.Int64N(int64(len(pool)-i)))
		pool[i], pool[other] = pool[other], pool[i]
	}
	return pool[:BingoSize]
}

// LineStocks selects ten normal row/column prizes and two premium diagonal
// prizes. This allocation is a local rule, not an extracted server algorithm.
func (s *BingoSet) LineStocks(rng Rand) []int {
	stocks := make([]int, 12)
	for index := range stocks {
		pool := s.Level2
		if index >= 10 {
			pool = s.Level1
		}
		var total int64
		for _, prize := range pool {
			total += prize.Weight
		}
		pick := rng.Int64N(total)
		for _, prize := range pool {
			if pick < prize.Weight {
				stocks[index] = prize.StockID
				break
			}
			pick -= prize.Weight
		}
	}
	return stocks
}

// Number draws an unmarked board number with the exported per-progress
// probability / 10000, otherwise a number that cannot activate a new cell.
// Keeping misses distinct prevents retries from silently granting a hit.
func (b *Bingo) Number(numbers []int, marked uint32, rng Rand) int {
	count := bits.OnesCount32(marked & BingoFullMask)
	if count >= BingoSize {
		return 0
	}
	hit := rng.Int64N(10000) < int64(b.DuplicateProbs[count])
	var choices []int
	if hit {
		for i, number := range numbers {
			if marked&(1<<i) == 0 {
				choices = append(choices, number)
			}
		}
	} else {
		unmarked := map[int]bool{}
		for i, number := range numbers {
			if marked&(1<<i) == 0 {
				unmarked[number] = true
			}
		}
		for number := 1; number <= BingoNumberMax; number++ {
			if !unmarked[number] {
				choices = append(choices, number)
			}
		}
	}
	return choices[rng.Int64N(int64(len(choices)))]
}

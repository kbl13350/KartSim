package lottery

import (
	"fmt"
	"math/rand/v2"
	"slices"
	"testing"
)

type bingoRand func(int64) int64

func (r bingoRand) Int64N(n int64) int64 { return r(n) }

func TestBingoNumbersUniqueAndInRange(t *testing.T) {
	for _, tc := range []struct {
		name string
		rng  Rand
	}{
		{"first", fixed(0)},
		{"last", bingoRand(func(n int64) int64 { return n - 1 })},
		{"seeded", rand.New(rand.NewPCG(1, 2))},
	} {
		t.Run(tc.name, func(t *testing.T) {
			for range 32 {
				numbers := BingoNumbers(tc.rng)
				if len(numbers) != 25 {
					t.Fatalf("board has %d numbers, want 25", len(numbers))
				}
				seen := map[int]bool{}
				for _, number := range numbers {
					if number < 1 || number > 50 || seen[number] {
						t.Fatalf("invalid or duplicate number %d in %v", number, numbers)
					}
					seen[number] = true
				}
			}
		})
	}
}

func TestBingoLinesCompleteAndMissingCell(t *testing.T) {
	want := [12][5]int{
		{0, 1, 2, 3, 4}, {5, 6, 7, 8, 9}, {10, 11, 12, 13, 14},
		{15, 16, 17, 18, 19}, {20, 21, 22, 23, 24},
		{0, 5, 10, 15, 20}, {1, 6, 11, 16, 21}, {2, 7, 12, 17, 22},
		{3, 8, 13, 18, 23}, {4, 9, 14, 19, 24},
		{0, 6, 12, 18, 24}, {4, 8, 12, 16, 20},
	}
	if got := BingoLines(); got != want {
		t.Fatalf("lines %v, want %v", got, want)
	}
	if got := BingoCompletedLines(BingoFullMask); got != 0xfff {
		t.Errorf("full board completed %#x lines, want all 12", got)
	}
	if got := BingoCompletedLines(0); got != 0 {
		t.Errorf("empty board completed %#x lines", got)
	}
	for index, line := range want {
		var marked uint32
		for _, cell := range line {
			marked |= 1 << cell
		}
		if got := BingoCompletedLines(marked); got != 1<<index {
			t.Errorf("line %d alone completed %#x lines", index, got)
		}
		for _, missing := range line {
			if got := BingoCompletedLines(marked &^ (1 << missing)); got != 0 {
				t.Errorf("line %d without cell %d completed %#x lines", index, missing, got)
			}
		}
	}
}

func TestBingoNumberProbabilityExtremes(t *testing.T) {
	// Odd numbers distinguish board cells from the 25 numbers outside it.
	numbers := make([]int, 25)
	for i := range numbers {
		numbers[i] = i*2 + 1
	}
	for count := range 25 {
		t.Run(fmt.Sprintf("marked_%d", count), func(t *testing.T) {
			var marked uint32
			for i := range count {
				marked |= 1 << ((i*7 + 3) % 25)
			}
			for _, hit := range []bool{true, false} {
				bingo := &Bingo{DuplicateProbs: make([]int, 25)}
				roll, choices := int64(9999), 25-count
				if hit {
					bingo.DuplicateProbs[count] = 10000
				} else {
					for i := range bingo.DuplicateProbs {
						bingo.DuplicateProbs[i] = 10000
					}
					bingo.DuplicateProbs[count] = 0
					roll, choices = 0, 25+count
				}
				seen := map[int]bool{}
				for pick := range choices {
					calls := 0
					rng := bingoRand(func(n int64) int64 {
						calls++
						value := int64(pick)
						if calls == 1 {
							value = roll
						}
						if value < 0 || value >= n {
							t.Fatalf("random choice %d outside [0, %d)", value, n)
						}
						return value
					})
					number := bingo.Number(numbers, marked, rng)
					if number < 1 || number > 50 {
						t.Fatalf("hit=%v drew number %d outside 1..50", hit, number)
					}
					cell := slices.Index(numbers, number)
					activates := cell >= 0 && marked&(1<<cell) == 0
					if activates != hit {
						t.Fatalf("hit=%v drew %d at cell %d with marked=%025b", hit, number, cell, marked)
					}
					seen[number] = true
				}
				if len(seen) != choices {
					t.Errorf("hit=%v reached %d numbers, want %d", hit, len(seen), choices)
				}
			}
		})
	}
	if got := (&Bingo{}).Number(numbers, BingoFullMask, bingoRand(func(int64) int64 {
		t.Fatal("a completed board must not draw again")
		return 0
	})); got != 0 {
		t.Errorf("completed board drew %d, want 0", got)
	}
}

func TestBingoEmbeddedPrizesAndThresholds(t *testing.T) {
	data := defaultData(t)
	bingo := data.Bingo
	if bingo == nil {
		t.Fatal("embedded Bingo event missing")
	}
	if bingo.EventID != 16 || bingo.LotteryItemID != 1241 || bingo.EventItemID != 1242 ||
		!bingo.NumberChangeEnabled || len(bingo.Sets) != 5 {
		t.Fatalf("Bingo event %+v", bingo)
	}
	wantDuplicate := []int{10000, 9000, 8500, 7500, 8000, 7000, 6000, 4000, 3500, 4000,
		4500, 5000, 4500, 2500, 2500, 1800, 1500, 550, 2000, 750, 950, 200, 300, 80, 15}
	wantChange := []int{10000, 9500, 9000, 8500, 8500, 7500, 6500, 7500, 4500, 5000,
		5500, 5000, 4500, 4000, 3000, 2700, 2000, 900, 2000, 1200, 1000, 400, 550, 110, 25}
	if !slices.Equal(bingo.DuplicateProbs, wantDuplicate) || !slices.Equal(bingo.NumberChangeProbs, wantChange) {
		t.Fatalf("Bingo probability tables %v / %v", bingo.DuplicateProbs, bingo.NumberChangeProbs)
	}
	for _, want := range []struct{ id, completion, mileage int }{
		{1, 32337, 900}, {2, 32338, 600}, {3, 30415, 900}, {4, 30416, 600}, {5, 30132, 400},
	} {
		set := bingo.Set(want.id)
		if set == nil || set.ReplaceStockID != 10775 || set.MileagePoints != want.mileage ||
			!slices.Equal(set.CompleteStockIDs, []int{want.completion}) || len(set.Level1) != 3 || len(set.Level2) != 23 {
			t.Fatalf("Bingo set %d: %+v", want.id, set)
		}
		for _, id := range []int{set.ReplaceStockID, want.completion} {
			if len(data.Stock(id)) == 0 {
				t.Errorf("Bingo set %d has empty reward stock %d", want.id, id)
			}
		}
		for _, pool := range [][]BingoWeight{set.Level1, set.Level2} {
			for _, reward := range pool {
				if reward.Weight != 1 || len(data.Stock(reward.StockID)) == 0 {
					t.Errorf("Bingo set %d line reward %+v", want.id, reward)
				}
			}
		}
	}
}

func TestBingoLineStocksWeightedPools(t *testing.T) {
	set := &BingoSet{
		Level1: []BingoWeight{{StockID: 101, Weight: 1}, {StockID: 102, Weight: 3}},
		Level2: []BingoWeight{{StockID: 201, Weight: 2}, {StockID: 202, Weight: 3}, {StockID: 203, Weight: 1}},
	}
	// Enumerate every weighted interval, including its first and last value.
	level1 := []int{101, 102, 102, 102}
	level2 := []int{201, 201, 202, 202, 202, 203}
	for roll := range 12 {
		stocks := set.LineStocks(fixed(roll))
		if len(stocks) != 12 {
			t.Fatalf("%d line prizes, want 12", len(stocks))
		}
		for line, stock := range stocks {
			want := level2[roll%6]
			if line >= 10 {
				want = level1[roll%4]
			}
			if stock != want {
				t.Errorf("roll %d, line %d: stock %d, want %d", roll, line, stock, want)
			}
		}
	}
}

package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"net/http"
	"strconv"

	"kartsim/internal/data/lottery"
	"kartsim/internal/shared/apierr"
)

var (
	errBingoUnavailable = apierr.New(http.StatusNotFound, "BINGO_UNAVAILABLE")
	errBingoLocked      = apierr.New(http.StatusConflict, "BINGO_BOARD_LOCKED")
	errBingoNotReady    = apierr.New(http.StatusConflict, "BINGO_NOT_READY")
	errBingoSet         = apierr.New(http.StatusBadRequest, "INVALID_BINGO_SET")
)

// BingoProgress is the authoritative account/event card, including rewards
// assigned when it was created. Switching sets retains the shared points.
type BingoProgress struct {
	EventID    int    `json:"eventId"`
	SetID      int    `json:"setId"`
	Round      int64  `json:"round"`
	Numbers    []int  `json:"numbers"`
	LineStocks []int  `json:"lineStocks"`
	Marked     uint32 `json:"marked"`
	Rewarded   uint32 `json:"rewarded"`
	LastNumber int    `json:"lastNumber"`
	Points     int64  `json:"points"`
}

type BingoStep struct {
	Number    int   `json:"number"`
	Duplicate bool  `json:"duplicate"`
	Lines     []int `json:"lines"`
}

func newBingoBoard(def *lottery.Bingo, setID int, round, points int64, rng lottery.Rand) *BingoProgress {
	set := def.Set(setID)
	return &BingoProgress{EventID: def.EventID, SetID: setID, Round: round, Points: points,
		Numbers: lottery.BingoNumbers(rng), LineStocks: set.LineStocks(rng)}
}

func (t *lotteryTx) saveBingo(state *BingoProgress) error {
	encoded, err := json.Marshal(state)
	if err != nil {
		return err
	}
	_, err = t.l.tx.ExecContext(t.l.ctx, `INSERT INTO bingo_boards(account_id, event_id, state_json, updated_at)
		VALUES(?, ?, ?, ?) AS incoming ON DUPLICATE KEY UPDATE state_json = incoming.state_json,
		updated_at = incoming.updated_at`, t.l.accountID, state.EventID, string(encoded), t.l.now)
	return err
}

func (t *lotteryTx) loadBingo(rng lottery.Rand) (*BingoProgress, error) {
	def := t.data.Bingo
	if def == nil {
		return nil, errBingoUnavailable
	}
	var encoded string
	err := t.l.tx.QueryRowContext(t.l.ctx, `SELECT state_json FROM bingo_boards
		WHERE account_id = ? AND event_id = ? FOR UPDATE`, t.l.accountID, def.EventID).Scan(&encoded)
	if errors.Is(err, sql.ErrNoRows) {
		state := newBingoBoard(def, def.Sets[0].ID, 1, 0, rng)
		return state, t.saveBingo(state)
	}
	if err != nil {
		return nil, err
	}
	state := &BingoProgress{}
	if err = json.Unmarshal([]byte(encoded), state); err != nil {
		return nil, err
	}
	if state.EventID != def.EventID || def.Set(state.SetID) == nil || state.Round < 1 || state.Points < 0 ||
		len(state.Numbers) != lottery.BingoSize || len(state.LineStocks) != 12 ||
		state.Marked & ^lottery.BingoFullMask != 0 || state.Rewarded & ^uint32(4095) != 0 {
		return nil, errors.New("invalid stored bingo board")
	}
	seen := map[int]bool{}
	for _, number := range state.Numbers {
		if number < 1 || number > lottery.BingoNumberMax || seen[number] {
			return nil, errors.New("invalid stored bingo numbers")
		}
		seen[number] = true
	}
	for _, stock := range state.LineStocks {
		if _, ok := t.data.StockByID(stock); !ok {
			return nil, errors.New("missing stored bingo line reward")
		}
	}
	return state, nil
}

// BingoState creates a card once, then reads it with the same account lock as
// draws. Opening two browser tabs cannot create two independently funded cards.
func (s *Store) BingoState(ctx context.Context, accountID string, data *lottery.Data, rng lottery.Rand, now int64) (*BingoProgress, error) {
	var state *BingoProgress
	err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		l, err := s.lockLedger(ctx, tx, accountID, now)
		if err != nil {
			return err
		}
		state, err = newLotteryTx(l, data).loadBingo(rng)
		return err
	})
	return state, err
}

func bingoStop(state *BingoProgress, def *lottery.Bingo) string {
	if state.Marked == lottery.BingoFullMask {
		return "BINGO_COMPLETE"
	}
	if state.Points >= int64(def.Set(state.SetID).MileagePoints) {
		return "BINGO_MILEAGE_READY"
	}
	return ""
}

func (t *lotteryTx) bingoPrize(state *BingoProgress, stockID int, ref string) (Draw, error) {
	stock, _ := t.data.StockByID(stockID)
	replace := false
	for _, item := range stock.Items {
		if _, currency := lottery.CurrencyOf(item.Key()); currency {
			continue
		}
		h, err := t.holding(item.Key())
		if err != nil {
			return Draw{}, err
		}
		if t.data.IsCountItem(item.Key()) {
			replace = replace || h.amount(t.l.now)+item.Count > MaxQuantity
		} else {
			replace = replace || h.permanent(t.l.now)
		}
	}
	if replace {
		stock, _ = t.data.StockByID(t.data.Bingo.Set(state.SetID).ReplaceStockID)
	}
	items, err := t.grant(stock, SourceLottery, ReasonLottery, ref)
	return Draw{Stocks: []int{stock.StockID}, Items: items}, err
}

// advanceBingo runs after an actual successful use, in that same transaction.
// A replay never reaches here, and event materials never change shared points.
func (t *lotteryTx) advanceBingo(state *BingoProgress, itemID int, rng lottery.Rand, ref string) (*BingoStep, []Draw, error) {
	def := t.data.Bingo
	number := def.Number(state.Numbers, state.Marked, rng)
	step := &BingoStep{Number: number, Duplicate: true, Lines: []int{}}
	for index, cell := range state.Numbers {
		if cell == number && state.Marked&(1<<index) == 0 {
			state.Marked |= 1 << index
			step.Duplicate = false
			break
		}
	}
	state.LastNumber = number
	if itemID == def.LotteryItemID {
		state.Points++
	}
	newLines := lottery.BingoCompletedLines(state.Marked) & ^state.Rewarded
	prizes := []Draw{}
	for index, stockID := range state.LineStocks {
		if newLines&(1<<index) == 0 {
			continue
		}
		prize, err := t.bingoPrize(state, stockID, ref+":line:"+strconv.Itoa(index))
		if err != nil {
			return nil, nil, err
		}
		prizes = append(prizes, prize)
		step.Lines = append(step.Lines, index)
		state.Rewarded |= 1 << index
	}
	return step, prizes, t.saveBingo(state)
}

func BingoMaterials(data *lottery.Data) []lottery.ItemKey {
	if data.Bingo == nil {
		return nil
	}
	keys := []lottery.ItemKey{{Category: lottery.Category, ItemID: data.Bingo.LotteryItemID}}
	if data.Bingo.EventItemID != 0 {
		keys = append(keys, lottery.ItemKey{Category: lottery.Category, ItemID: data.Bingo.EventItemID})
	}
	row, _ := data.Lottery(data.Bingo.LotteryItemID)
	if row.Key != 0 {
		keys = append(keys, lottery.ItemKey{Category: lottery.Category, ItemID: row.Key})
	}
	return keys
}

type BingoAction struct {
	AccountID, RequestID, Mode string
	SetID                      int
	Data                       *lottery.Data
	Rand                       lottery.Rand
	Now                        int64
}

// BingoChange selects an unlocked card or claims its completion/mileage prize.
// Every action, including a selection, stores its idempotent answer.
func (s *Store) BingoChange(ctx context.Context, in BingoAction) (DrawResult, error) {
	if in.Data.Bingo == nil {
		return DrawResult{}, errBingoUnavailable
	}
	if in.Mode != "select" && in.Mode != "board" && in.Mode != "mileage" {
		return DrawResult{}, errBingoNotReady
	}
	if in.Mode == "select" && in.Data.Bingo.Set(in.SetID) == nil {
		return DrawResult{}, errBingoSet
	}
	kind, ref := "bingo-"+in.Mode, in.SetID
	var result DrawResult
	err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		result = DrawResult{Draws: []Draw{}, Prizes: []Draw{}, Counters: map[string]int64{}}
		l, err := s.lockLedger(ctx, tx, in.AccountID, in.Now)
		if err != nil {
			return err
		}
		if replayed, err := replayDraw(ctx, tx, in.AccountID, in.RequestID, kind, ref, 0, &result); replayed || err != nil {
			return err
		}
		t := newLotteryTx(l, in.Data)
		state, err := t.loadBingo(in.Rand)
		if err != nil {
			return err
		}
		set := in.Data.Bingo.Set(state.SetID)
		points, nextSet := state.Points, state.SetID
		if in.Mode == "select" {
			if state.Marked != 0 {
				return errBingoLocked
			}
			nextSet = in.SetID
		} else {
			if (in.Mode == "board" && state.Marked != lottery.BingoFullMask) ||
				(in.Mode == "mileage" && points < int64(set.MileagePoints)) {
				return errBingoNotReady
			}
			for i, stockID := range set.CompleteStockIDs {
				prize, err := t.bingoPrize(state, stockID, in.RequestID+":final:"+strconv.Itoa(i))
				if err != nil {
					return err
				}
				result.Prizes = append(result.Prizes, prize)
			}
			if in.Mode == "mileage" {
				points = 0
			}
		}
		// Reselecting the current gift is a no-op, not a free card reroll.
		if in.Mode != "select" || nextSet != state.SetID {
			state = newBingoBoard(in.Data.Bingo, nextSet, state.Round+1, points, in.Rand)
		}
		if err := t.saveBingo(state); err != nil {
			return err
		}
		result.Bingo, result.Wallet = state, l.wallet
		if result.Holdings, err = t.holdingsOf(BingoMaterials(in.Data)); err != nil {
			return err
		}
		encoded, err := json.Marshal(result)
		if err != nil {
			return err
		}
		_, err = tx.ExecContext(ctx, `INSERT INTO lottery_draws(account_id,request_id,kind,ref,count,result_json,created_at)
			VALUES(?,?,?,?,0,?,?)`, in.AccountID, in.RequestID, kind, ref, string(encoded), in.Now)
		return err
	})
	return result, err
}

// intRand adapts the existing box-opening RNG without changing its API.
type intRand func(int) int

func (r intRand) Int64N(n int64) int64 { return int64(r(int(n))) }

func bingoReadinessError(state *BingoProgress, data *lottery.Data) error {
	if stop := bingoStop(state, data.Bingo); stop != "" {
		return apierr.New(http.StatusConflict, stop)
	}
	return nil
}

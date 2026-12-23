package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strconv"

	"kartsim/internal/data/economy"
	"kartsim/internal/data/lottery"
	"kartsim/internal/data/quest"
	"kartsim/internal/data/season"
	"kartsim/internal/shared/apierr"
)

var (
	errSeasonAction  = apierr.New(http.StatusBadRequest, "INVALID_SEASON_ACTION")
	errSeasonClosed  = apierr.New(http.StatusConflict, "SEASON_CLOSED")
	errSeasonLocked  = apierr.New(http.StatusConflict, "SEASON_LOCKED")
	errSeasonClaimed = apierr.New(http.StatusConflict, "SEASON_CLAIMED")
	errSeasonLimit   = apierr.New(http.StatusConflict, "SEASON_LIMIT")
	errSeasonOwned   = apierr.New(http.StatusConflict, "SEASON_OWNED")
)

type SeasonAction struct {
	Scrap     []GarageChoice `json:"scrap,omitempty"`
	RequestID string         `json:"requestId"`
	Action    string         `json:"action"`
	Key       string         `json:"key,omitempty"`
	Index     int            `json:"index,omitempty"`
	Stock     int            `json:"stock,omitempty"`
	Price     int            `json:"price,omitempty"`
	Battle    *CampaignInput `json:"battle,omitempty"`
	Moves     []PixelMove    `json:"moves,omitempty"`
}
type SeasonResult struct {
	Components []season.Component `json:"components,omitempty"`
	Message    string             `json:"message"`
	Stocks     []int              `json:"stocks,omitempty"`
	Wallet     Wallet             `json:"wallet"`
	Score      int                `json:"score,omitempty"`
	Battle     *CampaignRun       `json:"battle,omitempty"`
	Round      *PixelRound        `json:"round,omitempty"`
}
type SeasonView struct {
	Now       int64            `json:"now"`
	Day       int64            `json:"day"`
	Week      int64            `json:"week"`
	CreatedAt int64            `json:"createdAt"`
	Wallet    Wallet           `json:"wallet"`
	State     seasonState      `json:"state"`
	Holdings  map[string]int   `json:"holdings"`
	Usage     map[string]int64 `json:"usage"`
	Tasks     map[int]int64    `json:"tasks"`
	Daily     []int64          `json:"daily"`
	Jackpot   int              `json:"jackpot"`
}

func (s *Store) SeasonView(ctx context.Context, id string, now int64) (SeasonView, error) {
	var view SeasonView
	err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		l, err := s.lockLedger(ctx, tx, id, now)
		if err != nil {
			return err
		}
		t, err := lockSeason(ctx, tx, id, now)
		if err != nil {
			return err
		}
		if t.state.ReturnAt > 0 && t.state.Wishes.Day < season.DayStart(now, 6) {
			if err = t.rollWishes(); err != nil {
				return err
			}
			if err = t.save(); err != nil {
				return err
			}
		}
		view = SeasonView{Now: now, Day: season.DayStart(now, 0), Week: quest.PeriodOf(quest.ResetWeekly, now).Start, Wallet: l.wallet, State: t.state,
			Tasks: map[int]int64{}, Usage: map[string]int64{}, Holdings: map[string]int{}, Daily: make([]int64, 3)}
		if err = tx.QueryRowContext(ctx, "SELECT created_at FROM accounts WHERE id=?", id).Scan(&view.CreatedAt); err != nil {
			return err
		}
		for _, q := range season.Data.Tasks {
			view.Tasks[q.ID] = t.state.Progress[taskKey(q.ID, q.Reset, now)]
		}
		for _, c := range t.state.Wishes.Cards {
			view.Tasks[c.ID] = c.Progress
		}
		for _, o := range season.Data.Offers {
			view.Usage[o.ID] = t.state.Progress[seasonKey(o.ID, o.Reset, now)]
		}
		rows, err := tx.QueryContext(ctx, `SELECT category,item_id,quantity FROM inventory_items WHERE account_id=? AND category IN(23,34,56)
   AND system_key='' AND quantity>0 AND (expires_at IS NULL OR expires_at>?)`, id, now)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var c, i, n int
			if err = rows.Scan(&c, &i, &n); err != nil {
				return err
			}
			view.Holdings[fmt.Sprintf("%d:%d", c, i)] = n
		}
		if err = rows.Err(); err != nil {
			return err
		}
		rows, err = tx.QueryContext(ctx, "SELECT quest_id,value FROM quest_progress WHERE account_id=? AND period=? AND quest_id BETWEEN 9301 AND 9303", id, quest.PeriodOf(quest.ResetDaily, now).Key)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var i int
			var v int64
			if err = rows.Scan(&i, &v); err != nil {
				return err
			}
			view.Daily[i-9301] = v
		}
		if err = rows.Err(); err != nil {
			return err
		}
		j := season.Data.Jackpot
		_, end := j.Bounds(now)
		err = tx.QueryRowContext(ctx, "SELECT place FROM season_jackpot WHERE event_id=? AND draw_at=? AND account_id=?", j.ID, end, id).Scan(&view.Jackpot)
		if errors.Is(err, sql.ErrNoRows) {
			view.Jackpot = -1
			return nil
		}
		return err
	})
	return view, err
}

func (s *Store) SeasonAction(ctx context.Context, id string, now int64, in SeasonAction) (SeasonResult, error) {
	var result SeasonResult
	if len(in.Key) > 96 || len(in.Action) > 30 || in.RequestID == "" || len(in.Moves) > 128 || len(in.Scrap) > 16 {
		return result, errSeasonAction
	}
	command := seasonCommand(in)
	err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		result = SeasonResult{}
		l, err := s.lockLedger(ctx, tx, id, now)
		if err != nil {
			return err
		}
		var original, raw string
		err = tx.QueryRowContext(ctx, "SELECT command,result_json FROM season_receipts WHERE account_id=? AND request_id=?", id, in.RequestID).Scan(&original, &raw)
		if err == nil {
			if original != command {
				return errRequestIDReuse
			}
			return json.Unmarshal([]byte(raw), &result)
		}
		if !errors.Is(err, sql.ErrNoRows) {
			return err
		}
		t, err := lockSeason(ctx, tx, id, now)
		if err != nil {
			return err
		}
		data, err := lottery.Default()
		if err != nil {
			return err
		}
		inv := newLotteryTx(l, data)
		switch in.Action {
		case "disassemble", "pieceExchange":
			err = s.garageAction(t, in, &result)
		case "exchange", "mix":
			err = t.exchange(in, inv, &result)
		case "activate", "level", "pass", "passAll":
			err = t.pass(in, inv, &result)
		case "attend":
			err = t.attend(&result)
		case "wishChange", "wishClaim", "wishComplete":
			err = t.wishAction(in, inv, &result)
		case "promise", "checkin":
			err = t.promise(in, &result)
		case "online":
			err = t.online(in, &result)
		case "campaignStart", "campaignEnd":
			err = t.campaign(in, l, &result)
		case "pixelStart", "pixelEnd":
			err = t.pixel(in, inv, &result)
		default:
			return errSeasonAction
		}
		if err != nil {
			return err
		}
		if len(result.Stocks) > 0 {
			if err = t.award("season", result.Message, result.Stocks); err != nil {
				return err
			}
		}
		if err = t.save(); err != nil {
			return err
		}
		result.Wallet = l.wallet
		encoded, err := json.Marshal(result)
		if err != nil {
			return err
		}
		_, err = tx.ExecContext(ctx, `INSERT INTO season_receipts(account_id,request_id,command,result_json,created_at)
   VALUES(?,?,?,?,?)`, id, in.RequestID, command, string(encoded), now)
		return err
	})
	return result, err
}

func (t *seasonTx) exchange(in SeasonAction, inv *lotteryTx, result *SeasonResult) error {
	offer := season.Data.Offer(in.Key)
	if offer == nil || offer.Group != in.Action {
		return errSeasonAction
	}
	if !offer.Active(t.now) {
		return errSeasonClosed
	}
	key := seasonKey(offer.ID, offer.Reset, t.now)
	if offer.Limit > 0 && t.state.Progress[key] >= int64(offer.Limit) {
		return errSeasonLimit
	}
	for _, stock := range offer.Stocks {
		for _, i := range season.Data.Rewards[stock].Items {
			k := lottery.ItemKey{Category: i.Category, ItemID: i.ItemID}
			if inv.data.IsCountItem(k) {
				continue
			}
			h, err := inv.holding(k)
			if err != nil {
				return err
			}
			if h.permanent(t.now) {
				return errSeasonOwned
			}
		}
	}
	for _, cost := range offer.Costs {
		if ok, err := inv.consume(lottery.ItemKey{Category: cost.Category, ItemID: cost.ItemID}, cost.Count); err != nil {
			return err
		} else if !ok {
			return errNotEnoughItems
		}
	}
	t.state.Progress[key]++
	result.Message = offer.Label
	result.Stocks = offer.Stocks
	return nil
}

func (t *seasonTx) pass(in SeasonAction, inv *lotteryTx, result *SeasonResult) error {
	p := season.Data.Pass
	if !p.Active(t.now) {
		return errSeasonClosed
	}
	if in.Action == "passAll" {
		for _, track := range p.Tracks {
			if track.Kind == "premium" && !t.state.Premium || track.Kind == "special" && !t.state.Special {
				continue
			}
			points := t.state.PassPoints
			if track.Kind == "special" {
				points = t.state.SpecialPoints
			}
			for _, stage := range track.Stages {
				k := "pass." + track.Kind + "." + strconv.Itoa(stage.Level)
				if stage.Points > points || t.state.Claimed[k] {
					continue
				}
				t.state.Claimed[k] = true
				result.Stocks = append(result.Stocks, stage.Stocks...)
			}
		}
		if len(result.Stocks) == 0 {
			return errSeasonClaimed
		}
		result.Message = "获得跑跑通行证奖励"
		return nil
	}
	track := p.Track(in.Key)
	if track == nil {
		return errSeasonAction
	}
	s := &t.state
	switch in.Action {
	case "activate":
		if in.Key != "premium" && in.Key != "special" {
			return errSeasonAction
		}
		if in.Key == "premium" && s.Premium || in.Key == "special" && s.Special {
			return errSeasonClaimed
		}
		normal := p.Track("normal")
		if in.Key == "special" && (!s.Premium || normal.Level(s.PassPoints) != len(normal.Stages)) {
			return errSeasonLocked
		}
		key := lottery.ItemKey{Category: 23, ItemID: track.Item}
		count, err := inv.amount(key)
		if err != nil {
			return err
		}
		if count > 0 {
			if ok, err := inv.consume(key, 1); err != nil {
				return err
			} else if !ok {
				return errNotEnoughItems
			}
		} else {
			if in.Price != track.Price || in.Price <= 0 {
				return errPriceChanged
			}
			if ok, err := inv.l.add(economy.Coupon, -int64(in.Price), "pass", in.RequestID, p.Name); err != nil {
				return err
			} else if !ok {
				return errRequestIDReuse
			}
		}
		if in.Key == "premium" {
			s.Premium = true
		} else {
			s.Special = true
		}
		result.Message = "通行证已激活"
	case "level":
		if in.Key != "normal" || in.Index < 1 || in.Index > 1000 {
			return errSeasonAction
		}
		remaining := track.Stages[len(track.Stages)-1].Points - s.PassPoints
		if remaining < in.Index {
			return errSeasonLimit
		}
		if ok, err := inv.consume(lottery.ItemKey{Category: 23, ItemID: 96}, in.Index); err != nil {
			return err
		} else if !ok {
			return errNotEnoughItems
		}
		s.PassPoints += in.Index
		if err := addPassPoints(t.ctx, t.tx, t.id, in.Index, t.now); err != nil {
			return err
		}
		result.Message = "已使用通行证升级券"
	case "pass":
		if in.Index < 1 || in.Index > len(track.Stages) {
			return errSeasonAction
		}
		if in.Key == "premium" && !s.Premium || in.Key == "special" && !s.Special {
			return errSeasonLocked
		}
		points := s.PassPoints
		if in.Key == "special" {
			points = s.SpecialPoints
		}
		stage := track.Stages[in.Index-1]
		if points < stage.Points {
			return errSeasonLocked
		}
		k := "pass." + in.Key + "." + strconv.Itoa(in.Index)
		if s.Claimed[k] {
			return errSeasonClaimed
		}
		s.Claimed[k] = true
		result.Stocks = stage.Stocks
		result.Message = fmt.Sprintf("跑跑通行证 第 %d 级", stage.Level)
	}
	return nil
}

func (t *seasonTx) attend(result *SeasonResult) error {
	a := season.Data.Attend
	if !a.Active(t.now) {
		return errSeasonClosed
	}
	day := season.DayStart(t.now, 0)
	s := &t.state
	if s.LastVisit >= day || s.Attendance >= len(a.Stages) {
		return errSeasonClaimed
	}
	stage := a.Stages[s.Attendance]
	result.Stocks = append(result.Stocks, stage.Stocks...)
	result.Message = fmt.Sprintf("第 %d 次签到", stage.Level)
	if s.Attendance > 0 && s.Attendance <= len(a.Goals) && s.Progress[fmt.Sprintf("distance.%d", s.LastVisit)] >= a.Goals[s.Attendance-1] {
		result.Stocks = append(result.Stocks, stage.Upgrade...)
		s.Claimed[fmt.Sprintf("attendUpgrade.%d", stage.Level)] = true
		result.Message += " · 已升级"
	}
	s.LastVisit = day
	s.Attendance++
	return nil
}

// Start the original 10-day default if the player leaves the first login
// day without picking a duration. The voucher is issued on that first login.
func (t *seasonTx) offerPromise() error {
	s := &t.state
	if s.PromiseDays > 0 || !season.Data.Back.Active(t.now) {
		return nil
	}
	var created int64
	if s.ReturnAt == 0 {
		if err := t.tx.QueryRowContext(t.ctx, "SELECT created_at FROM accounts WHERE id=?", t.id).Scan(&created); err != nil {
			return err
		}
	}
	for _, p := range season.Data.Promises {
		if !p.Active(t.now) || p.Target == "return" && s.ReturnAt == 0 || p.Target == "newbie" && !p.Active(created) {
			continue
		}
		start := s.ReturnAt
		if p.Target == "newbie" {
			start = created
		}
		if start <= 0 || start > t.now {
			continue
		}
		if !s.Claimed["promise.welcome"] {
			if err := t.award("season", "初次约定凭证", season.Data.PromiseWelcome); err != nil {
				return err
			}
			s.Claimed["promise.welcome"] = true
		}
		next := season.DayStart(start, 0) + season.Day
		if next <= t.now {
			for _, c := range p.Choices {
				if len(c.Stages) == 10 {
					s.PromiseDays = 10
					s.PromiseTarget = p.Target
					s.PromiseAt = next
					break
				}
			}
		}
		break
	}
	return nil
}

func (t *seasonTx) promise(in SeasonAction, result *SeasonResult) error {
	if err := t.offerPromise(); err != nil {
		return err
	}
	s := &t.state
	var created int64
	if err := t.tx.QueryRowContext(t.ctx, "SELECT created_at FROM accounts WHERE id=?", t.id).Scan(&created); err != nil {
		return err
	}
	for _, p := range season.Data.Promises {
		if !p.Active(t.now) || p.Target == "return" && s.ReturnAt == 0 || p.Target == "newbie" && !p.Active(created) {
			continue
		}
		if in.Action == "promise" {
			if s.PromiseDays != 0 {
				return errSeasonClaimed
			}
			for _, c := range p.Choices {
				if len(c.Stages) != in.Index {
					continue
				}
				s.PromiseTarget = p.Target
				s.PromiseDays = in.Index
				s.PromiseAt = t.now
				result.Message = "已与黑妞约定"
				return nil
			}
			return errSeasonAction
		}
		if s.PromiseTarget != p.Target {
			continue
		}
		for _, c := range p.Choices {
			if len(c.Stages) != s.PromiseDays {
				continue
			}
			if t.now >= season.DayStart(s.PromiseAt, 0)+int64(c.Days)*season.Day {
				return errSeasonClosed
			}
			key := fmt.Sprintf("promise.%d", season.DayStart(t.now, 0))
			if s.Claimed[key] || s.PromiseCount >= len(c.Stages) {
				return errSeasonClaimed
			}
			stage := c.Stages[s.PromiseCount]
			s.Claimed[key] = true
			s.PromiseCount++
			result.Message = fmt.Sprintf("黑妞的约定 第 %d 天", s.PromiseCount)
			result.Stocks = append(result.Stocks, stage.Stocks...)
			result.Stocks = append(result.Stocks, stage.Upgrade...)
			return nil
		}
	}
	return errSeasonLocked
}

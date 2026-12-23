package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"strconv"
	"strings"

	"kartsim/internal/data/lottery"
	"kartsim/internal/data/quest"
	"kartsim/internal/data/season"
	"kartsim/internal/shared/competition"
)

// Compact, sparse state keyed by the release season. Receipts and the
// cross-account limited draws have their own keys. Values are never accepted
// from the client.
type seasonState struct {
	Progress      map[string]int64 `json:"progress"`
	Claimed       map[string]bool  `json:"claimed"`
	Unique        map[string]bool  `json:"unique"`
	PassPoints    int              `json:"passPoints"`
	SpecialPoints int              `json:"specialPoints"`
	Premium       bool             `json:"premium"`
	Special       bool             `json:"special"`
	ReturnAt      int64            `json:"returnAt"`
	Wishes        wishState        `json:"wishes"`
	ReturnDays    int              `json:"returnDays"`
	Attendance    int              `json:"attendance"`
	LastVisit     int64            `json:"lastVisit"`
	LastPulse     int64            `json:"lastPulse"`
	Online        map[int]int64    `json:"online"`
	OnlineClaims  map[int]int      `json:"onlineClaims"`
	PromiseTarget string           `json:"promiseTarget"`
	PromiseDays   int              `json:"promiseDays"`
	PromiseAt     int64            `json:"promiseAt"`
	PromiseCount  int              `json:"promiseCount"`
	BP            int              `json:"battlePoints"`
	Campaign      *CampaignRun     `json:"campaign,omitempty"`
	Pixel         *PixelRound      `json:"pixel,omitempty"`
}

type seasonTx struct {
	ctx   context.Context
	tx    *sql.Tx
	id    string
	now   int64
	state seasonState
}

func lockSeason(ctx context.Context, tx *sql.Tx, id string, now int64) (*seasonTx, error) {
	sid := season.Data.Pass.ID
	if _, err := tx.ExecContext(ctx, `INSERT INTO season_accounts(account_id,season_id,state_json,updated_at)
 VALUES(?,?,'{}',?) ON DUPLICATE KEY UPDATE season_id=season_id`, id, sid, now); err != nil {
		return nil, err
	}
	var raw string
	if err := tx.QueryRowContext(ctx, "SELECT state_json FROM season_accounts WHERE account_id=? AND season_id=? FOR UPDATE", id, sid).Scan(&raw); err != nil {
		return nil, err
	}
	t := &seasonTx{ctx: ctx, tx: tx, id: id, now: now, state: seasonState{Progress: map[string]int64{}, Claimed: map[string]bool{}, Unique: map[string]bool{}, Online: map[int]int64{}, OnlineClaims: map[int]int{}}}
	if err := json.Unmarshal([]byte(raw), &t.state); err != nil {
		return nil, err
	}
	return t, nil
}

func (t *seasonTx) save() error {
	raw, err := json.Marshal(t.state)
	if err != nil {
		return err
	}
	_, err = t.tx.ExecContext(t.ctx, "UPDATE season_accounts SET state_json=?,updated_at=? WHERE account_id=? AND season_id=?", raw, t.now, t.id, season.Data.Pass.ID)
	return err
}

func seasonKey(name, reset string, now int64) string {
	if reset == "daily" || reset == "weekly" {
		return name + "." + quest.PeriodOf(reset, now).Key
	}
	return name
}
func taskKey(id int, reset string, now int64) string {
	return seasonKey("task."+strconv.Itoa(id), reset, now)
}
func (t *seasonTx) award(source, message string, ids []int) error {
	return seasonStocks(t.ctx, t.tx, t.id, source, message, ids, t.now)
}

func seasonStocks(ctx context.Context, tx *sql.Tx, id, source, message string, stocks []int, now int64) error {
	return rewardStocks(ctx, tx, id, source, message, stocks, season.Data.Rewards, now)
}

func rewardStocks(ctx context.Context, tx *sql.Tx, id, source, message string, stocks []int, rewards map[int]season.Reward, now int64) error {
	var entries []RewardBoxEntry
	for _, stockID := range stocks {
		stock, ok := rewards[stockID]
		if !ok {
			return fmt.Errorf("unknown season stock %d", stockID)
		}
		for _, i := range stock.Items {
			currency, _ := lottery.CurrencyOf(lottery.ItemKey{Category: i.Category, ItemID: i.ItemID})
			entries = append(entries, RewardBoxEntry{Source: source, Message: message, Name: i.Name, Category: i.Category, ItemID: i.ItemID, Count: i.Count, Days: i.Days, Currency: string(currency)})
		}
	}
	return addRewardBox(ctx, tx, id, entries, now)
}

// Called before replacing an account's previous activity timestamp.
func seasonLogin(ctx context.Context, tx *sql.Tx, id string, seen, now int64) error {
	if err := contestLogin(ctx, tx, id, now); err != nil {
		return err
	}
	b := season.Data.Back
	if !b.Active(now) || seen <= 0 || now-seen < int64(b.Offline)*season.Day {
		return nil
	}
	t, err := lockSeason(ctx, tx, id, now)
	if err != nil {
		return err
	}
	if t.state.ReturnAt != 0 {
		return nil
	}
	t.state.ReturnAt = now
	return t.save()
}

func seasonPassProgress(ctx context.Context, tx *sql.Tx, id string, qid int, now int64) error {
	pass := season.Data.Pass
	if !pass.Active(now) {
		return nil
	}
	day := int((now - pass.From) / season.Day)
	stage := qid - 9301
	if day < 0 || day >= len(pass.Days) || stage < 0 || stage >= len(pass.Days[day]) {
		return nil
	}
	t, err := lockSeason(ctx, tx, id, now)
	if err != nil {
		return err
	}
	key := fmt.Sprintf("dailyPass.%d.%d", day, stage)
	if t.state.Claimed[key] {
		return nil
	}
	points := pass.Days[day][stage].Points
	t.state.Claimed[key] = true
	t.state.PassPoints += points
	if t.state.Special {
		t.state.SpecialPoints += points
	}
	return t.save()
}

// Called by successful transactions (settlement, license award, social
// change, etc). The event check happens before the account row is created.
func seasonProgress(ctx context.Context, tx *sql.Tx, id string, now int64, e season.Signal) error {
	if id == "" {
		return nil
	}
	var active []season.Task
	for _, q := range season.Data.Tasks {
		if q.Active(now) && q.Gain(e) > 0 {
			active = append(active, q)
		}
	}
	attendance := season.Data.Attend.Active(now) && e.Kind == "race" && e.Meters > 0
	if len(active) == 0 && !attendance {
		return nil
	}
	t, err := lockSeason(ctx, tx, id, now)
	if err != nil {
		return err
	}
	return t.advance(e, active, attendance)
}

func (t *seasonTx) advance(e season.Signal, active []season.Task, attendance bool) error {
	ctx, tx, id, now := t.ctx, t.tx, t.id, t.now
	s := &t.state
	if err := t.rollWishes(); err != nil {
		return err
	}
	if attendance {
		day := season.DayStart(now, 0)
		k := fmt.Sprintf("distance.%d", day)
		s.Progress[k] = min(9000, s.Progress[k]+e.Meters)
	}
	// Evaluate prerequisites against the state before this result. A single
	// race cannot finish both steps of a chain.
	done := map[int]bool{}
	for _, q := range active {
		if q.Pre > 0 {
			done[q.Pre] = s.Claimed[taskKey(q.Pre, q.Reset, now)]
		}
	}
	for _, q := range active {
		if q.Group == "return" {
			if err := t.applyWish(q, e); err != nil {
				return err
			}
			continue
		}
		if q.Pre > 0 && !done[q.Pre] {
			continue
		}
		key := taskKey(q.ID, q.Reset, now)
		if s.Claimed[key] {
			continue
		}
		if e.Kind == "story" || e.Kind == "friend" {
			unique := key + "." + e.Key
			if e.Key == "" || s.Unique[unique] {
				continue
			}
			s.Unique[unique] = true
		}
		s.Progress[key] = min(q.Goal, s.Progress[key]+q.Gain(e))
		if s.Progress[key] < q.Goal {
			continue
		}
		s.Claimed[key] = true
		s.Progress[key+".at"] = now
		if err := t.award("season", q.Name, q.Stocks); err != nil {
			return err
		}
		if q.Emblem != 0 {
			if _, err := grantEmblem(ctx, tx, id, q.Emblem, EmblemSourceQuest, q.ID, now); err != nil {
				return err
			}
		}
	}
	return t.save()
}

func recordSeasonRace(ctx context.Context, tx *sql.Tx, in Settlement, r SettledResult, qr quest.Race) error {
	if !in.SeasonVerified || r.Left {
		return nil
	}
	if in.Rotation {
		if err := rotationAwards(ctx, tx, in, r, qr); err != nil {
			return err
		}
	}
	e := season.Signal{Kind: "race", Track: in.TrackID, Team: in.Team, Item: in.Item, Infinite: in.Infinite, RP: in.Gameplay == "rpSpeed" || in.Gameplay == "rpItem",
		Tier: in.Tier, Rotation: in.Rotation, Flag: competition.IsFlag(in.Gameplay), Crazy: in.Item && strings.HasSuffix(in.TrackID, "__crz"), Rank: r.Rank, Finished: qr.Finished, Won: qr.Won,
		Kart: r.Kart, Balloon: r.Balloon, Meters: qr.Meters, Club: qr.ClubMates, Boosts: int64(r.Boosts),
		WaterUses: int64(r.WaterUses), RocketHits: int64(r.RocketHits), WaterHits: int64(r.WaterHits)}
	return seasonProgress(ctx, tx, r.AccountID, in.CreatedAt, e)
}

func seasonSignIn(ctx context.Context, tx *sql.Tx, id string, now int64) error {
	if !season.Data.Back.Active(now) {
		return nil
	}
	var seen int64
	if err := tx.QueryRowContext(ctx, "SELECT last_seen_at FROM accounts WHERE id=?", id).Scan(&seen); err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			return nil
		}
		return err
	}
	return seasonLogin(ctx, tx, id, seen, now)
}

// EventQuestStates joins the active original tasks to the existing quest
// window. Reading the taskbar (including notices) never advances an event.
func (s *Store) EventQuestStates(ctx context.Context, id string, now int64) (map[int]QuestState, error) {
	data := map[int]QuestState{}
	for _, q := range season.Data.Tasks {
		if q.Group == "event" && q.Active(now) {
			data[q.ID] = QuestState{ID: q.ID}
		}
	}
	if len(data) == 0 {
		return data, nil
	}
	var raw string
	err := s.db.QueryRowContext(ctx, "SELECT state_json FROM season_accounts WHERE account_id=? AND season_id=?", id, season.Data.Pass.ID).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return data, nil
	}
	if err != nil {
		return nil, err
	}
	var state seasonState
	if err = json.Unmarshal([]byte(raw), &state); err != nil {
		return nil, err
	}
	for _, q := range season.Data.Tasks {
		if _, ok := data[q.ID]; !ok {
			continue
		}
		k := taskKey(q.ID, q.Reset, now)
		entry := QuestState{ID: q.ID, Value: state.Progress[k]}
		if state.Claimed[k] {
			entry.CompletedAt = max(int64(1), state.Progress[k+".at"])
		}
		data[q.ID] = entry
	}
	return data, nil
}

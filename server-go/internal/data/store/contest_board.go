package store

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"

	"kartsim/internal/data/season"
)

type ContestPosition struct {
	Points int `json:"points"`
	Total  int `json:"total"`
	Rank   int `json:"rank"`
	Grade  int `json:"grade"`
}
type ContestBest struct {
	Track    string `json:"track"`
	Kart     int    `json:"kart"`
	Time     int64  `json:"time"`
	Boosters int    `json:"boosters"`
	Crashes  int    `json:"crashes"`
	season.ContestDrive
}
type ContestRider struct {
	Name     string `json:"name"`
	Club     string `json:"club"`
	Me       bool   `json:"me"`
	Reported bool   `json:"reported"`
	ContestPosition
}
type ContestReceipt struct {
	Season int   `json:"season"`
	Week   int   `json:"week"`
	At     int64 `json:"at"`
	Stocks []int `json:"stocks"`
	Emblem int   `json:"emblem"`
	ContestPosition
}
type ContestRecord struct {
	Positions []ContestPosition     `json:"positions"`
	Best      map[int][]ContestBest `json:"best"`
}
type ContestBoard struct {
	ContestRecord
	Now     int64            `json:"now"`
	Season  int              `json:"season"`
	Week    int              `json:"week"`
	Open    bool             `json:"open"`
	Used    map[string]int   `json:"used"`
	Tickets int              `json:"tickets"`
	Ranks   []ContestRider   `json:"ranks"`
	Period  int              `json:"period"`
	Awards  []ContestReceipt `json:"awards"`
}

// Equal scores are separated by total driving time, then the first rider to
// reach that result. The account id only breaks an exact millisecond tie.
func contestPosition(ctx context.Context, q queryer, id string, sid, w int) (ContestPosition, error) {
	p := ContestPosition{Grade: -1}
	err := q.QueryRowContext(ctx, `SELECT COUNT(*),COALESCE(MAX(me.points),0),COALESCE(SUM(
  r.points>me.points OR (r.points=me.points AND (r.elapsed_ms<me.elapsed_ms OR
  (r.elapsed_ms=me.elapsed_ms AND (r.updated_at<me.updated_at OR (r.updated_at=me.updated_at AND r.account_id<me.account_id)))))),0)
  FROM contest_standings r LEFT JOIN contest_standings me ON me.season_id=r.season_id AND me.week_id=r.week_id AND me.account_id=?
  WHERE r.season_id=? AND r.week_id=?`, id, sid, w).Scan(&p.Total, &p.Points, &p.Rank)
	if err == nil && p.Points > 0 {
		p.Rank++
		p.Grade = season.ContestGrade(p.Rank, p.Total)
	}
	return p, err
}

func (s *Store) ContestView(ctx context.Context, id string, sid, period int, now int64) (ContestBoard, error) {
	cfg := season.Contest(sid, now)
	if cfg == nil || period < 0 || period > len(cfg.Weeks) {
		return ContestBoard{}, errSeasonAction
	}
	sid = cfg.ID
	b := ContestBoard{Now: now, Season: sid, Week: cfg.Week(now), Open: cfg.Open(now), Period: period,
		Used: map[string]int{}, Ranks: []ContestRider{}, Awards: []ContestReceipt{}}
	tx, err := s.db.BeginTx(ctx, &sql.TxOptions{ReadOnly: true, Isolation: sql.LevelRepeatableRead})
	if err != nil {
		return b, err
	}
	defer tx.Rollback()
	b.ContestRecord, err = contestRecords(ctx, tx, id, cfg)
	if err != nil {
		return b, err
	}
	err = tx.QueryRowContext(ctx, `SELECT COALESCE(MAX(quantity),0) FROM inventory_items WHERE account_id=? AND category=? AND item_id=? AND system_key='' AND
   (expires_at IS NULL OR expires_at>?)`, id, cfg.Ticket.Category, cfg.Ticket.ItemID, now).Scan(&b.Tickets)
	if err != nil {
		return b, err
	}
	rows, err := tx.QueryContext(ctx, `SELECT track_id,COUNT(*) FROM contest_entries WHERE account_id=? AND season_id=? AND week_id=? AND created_at>=? GROUP BY track_id`,
		id, sid, b.Week, season.DayStart(now, 0))
	if err != nil {
		return b, err
	}
	defer rows.Close()
	for rows.Next() {
		var name string
		var count int
		if err = rows.Scan(&name, &count); err != nil {
			return b, err
		}
		b.Used[name] = count
	}
	if err = rows.Err(); err != nil {
		return b, err
	}
	rows, err = tx.QueryContext(ctx, `SELECT a.nickname,COALESCE(c.name,''),p.account_id=?,p.points,f.rider_id IS NOT NULL
   FROM contest_standings p JOIN accounts a ON p.account_id=a.id LEFT JOIN club_members m ON m.account_id=a.id
   LEFT JOIN clubs c ON m.club_id=c.id
   LEFT JOIN contest_reports f ON f.rider_id=a.id AND f.season_id=p.season_id AND f.week_id=p.week_id AND f.account_id=?
   WHERE p.season_id=? AND p.week_id=? ORDER BY p.points DESC,p.elapsed_ms,p.updated_at,p.account_id LIMIT 100`, id, id, sid, period)
	if err != nil {
		return b, err
	}
	defer rows.Close()
	for rows.Next() {
		var r ContestRider
		if err = rows.Scan(&r.Name, &r.Club, &r.Me, &r.Points, &r.Reported); err != nil {
			return b, err
		}
		r.Rank = len(b.Ranks) + 1
		r.Total = b.Positions[period].Total
		r.Grade = season.ContestGrade(r.Rank, r.Total)
		b.Ranks = append(b.Ranks, r)
	}
	if err = rows.Err(); err != nil {
		return b, err
	}
	rows, err = tx.QueryContext(ctx, `SELECT claim_json FROM contest_standings WHERE account_id=? AND season_id=? AND claim_json IS NOT NULL ORDER BY week_id DESC`, id, sid)
	if err != nil {
		return b, err
	}
	defer rows.Close()
	for rows.Next() {
		var receipt ContestReceipt
		var raw []byte
		if err = rows.Scan(&raw); err != nil {
			return b, err
		}
		if err = json.Unmarshal(raw, &receipt); err != nil {
			return b, err
		}
		b.Awards = append(b.Awards, receipt)
	}
	if err = rows.Err(); err != nil {
		return b, err
	}
	return b, tx.Commit()
}

// The client instructs players to sign in within seven days of the end.
// Both a fresh login and resuming a saved session are eligible. A receipt
// and all reward-box rows are committed under the same standings row lock.
func contestLogin(ctx context.Context, tx *sql.Tx, id string, now int64) error {
	for _, cfg := range season.Competitive.Seasons {
		for w := 0; w <= len(cfg.Weeks); w++ {
			end := cfg.End(w)
			if now < end || now >= end+7*season.Day {
				continue
			}
			var claimed bool
			err := tx.QueryRowContext(ctx, `SELECT claim_json IS NOT NULL FROM contest_standings
    WHERE season_id=? AND week_id=? AND account_id=? FOR UPDATE`, cfg.ID, w, id).Scan(&claimed)
			if errors.Is(err, sql.ErrNoRows) || claimed {
				continue
			}
			if err != nil {
				return err
			}
			p, err := contestPosition(ctx, tx, id, cfg.ID, w)
			if err != nil {
				return err
			}
			if p.Grade < 0 {
				continue
			}
			prize := cfg.Prizes[w][season.ContestGroup(p.Grade)]
			message := fmt.Sprintf("竞争排位赛 第%d章 第%d赛季", cfg.Chapter, cfg.Number)
			if w > 0 {
				message += fmt.Sprintf(" 第%d周", w)
			}
			if err = rewardStocks(ctx, tx, id, "competitive", message, prize.Stocks, season.Competitive.Rewards, now); err != nil {
				return err
			}
			if prize.Emblem > 0 {
				if _, err = grantEmblem(ctx, tx, id, prize.Emblem, "competitive", cfg.ID*10+w, now); err != nil {
					return err
				}
			}
			raw, err := json.Marshal(ContestReceipt{Season: cfg.ID, Week: w, At: now, Stocks: prize.Stocks, Emblem: prize.Emblem, ContestPosition: p})
			if err != nil {
				return err
			}
			if _, err = tx.ExecContext(ctx, `UPDATE contest_standings SET claim_json=? WHERE account_id=? AND season_id=? AND week_id=?`, string(raw), id, cfg.ID, w); err != nil {
				return err
			}
		}
	}
	return nil
}

func (s *Store) ContestReport(ctx context.Context, id string, sid, week int, rider string, now int64) error {
	cfg := season.Contest(sid, now)
	if cfg == nil || cfg.ID != sid || now < cfg.From || now >= cfg.Until+7*season.Day || week < 0 || week > len(cfg.Weeks) {
		return errSeasonClosed
	}
	return inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		if _, err := s.lockLedger(ctx, tx, id, now); err != nil {
			return err
		}
		var target string
		var points int
		err := tx.QueryRowContext(ctx, `SELECT top100.account_id,top100.points FROM
    (SELECT * FROM contest_standings WHERE season_id=? AND week_id=? ORDER BY points DESC,elapsed_ms,updated_at,account_id LIMIT 100) top100
    JOIN accounts a ON a.id=top100.account_id WHERE a.nickname=?`, sid, week, rider).Scan(&target, &points)
		if errors.Is(err, sql.ErrNoRows) || target == id {
			return errSeasonAction
		}
		if err != nil {
			return err
		}
		var count, repeats int
		err = tx.QueryRowContext(ctx, `SELECT COUNT(*),COALESCE(SUM(rider_id=? AND week_id=?),0) FROM contest_reports WHERE account_id=? AND season_id=?`, target, week, id, sid).Scan(&count, &repeats)
		if err != nil || repeats > 0 {
			return err
		}
		if count >= season.Competitive.MaxReports {
			return errSeasonLimit
		}
		_, err = tx.ExecContext(ctx, `INSERT INTO contest_reports(account_id,season_id,week_id,rider_id,created_at,points) VALUES(?,?,?,?,?,?)`, id, sid, week, target, now, points)
		return err
	})
}
func contestRecords(ctx context.Context, tx *sql.Tx, id string, cfg *season.CompetitiveSeason) (ContestRecord, error) {
	b := ContestRecord{Best: map[int][]ContestBest{}}
	sid := cfg.ID
	for w := 0; w <= len(cfg.Weeks); w++ {
		pos, err := contestPosition(ctx, tx, id, sid, w)
		if err != nil {
			return b, err
		}
		b.Positions = append(b.Positions, pos)
	}
	rows, err := tx.QueryContext(ctx, `SELECT week_id,track_id,kart_id,elapsed_ms,crashes,boosters FROM contest_best WHERE season_id=? AND account_id=? ORDER BY week_id,track_id`, sid, id)
	if err != nil {
		return b, err
	}
	defer rows.Close()
	for rows.Next() {
		var w int
		var r ContestBest
		if err = rows.Scan(&w, &r.Track, &r.Kart, &r.Time, &r.Crashes, &r.Boosters); err != nil {
			return b, err
		}
		r.ContestDrive = season.Competitive.Tracks[r.Track].Score(r.Time, r.Crashes, r.Boosters)
		b.Best[w] = append(b.Best[w], r)
	}
	if err = rows.Err(); err != nil {
		return b, err
	}

	return b, nil
}
func (s *Store) ContestRiderRecord(ctx context.Context, sid, week int, rider string, now int64) (ContestRecord, error) {
	cfg := season.Contest(sid, now)
	if cfg == nil || sid != cfg.ID || week < 0 || week > len(cfg.Weeks) {
		return ContestRecord{}, errSeasonAction
	}
	tx, err := s.db.BeginTx(ctx, &sql.TxOptions{ReadOnly: true, Isolation: sql.LevelRepeatableRead})
	if err != nil {
		return ContestRecord{}, err
	}
	defer tx.Rollback()
	var id string
	err = tx.QueryRowContext(ctx, `SELECT top100.account_id FROM (SELECT account_id FROM contest_standings WHERE season_id=? AND week_id=?
 ORDER BY points DESC,elapsed_ms,updated_at,account_id LIMIT 100) top100 JOIN accounts a ON a.id=top100.account_id WHERE a.nickname=?`, sid, week, rider).Scan(&id)
	if errors.Is(err, sql.ErrNoRows) {
		return ContestRecord{}, errSeasonLocked
	}
	if err != nil {
		return ContestRecord{}, err
	}
	return contestRecords(ctx, tx, id, cfg)
}
func (s *Store) ContestGhost(ctx context.Context, id string, sid, week int, track string) ([]byte, error) {
	var replay []byte
	err := s.db.QueryRowContext(ctx, `SELECT replay FROM contest_best WHERE season_id=? AND week_id=? AND track_id=? AND account_id=?`, sid, week, track, id).Scan(&replay)
	if errors.Is(err, sql.ErrNoRows) || err == nil && len(replay) == 0 {
		return nil, errReplayMissing
	}
	return replay, err
}

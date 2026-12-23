package store

import (
	"context"
	"database/sql"
	"errors"
	"net/http"

	"kartsim/internal/data/economy"
	"kartsim/internal/data/season"
	"kartsim/internal/shared/apierr"
)

var (
	errContestKart = apierr.New(http.StatusConflict, "COMPETITIVE_KART")
	errContestRun  = apierr.New(http.StatusConflict, "INVALID_COMPETITIVE_RUN")
)

type ContestEntry struct {
	RequestID string `json:"requestId"`
	Season    int    `json:"season"`
	Week      int    `json:"week"`
	Track     string `json:"trackId"`
	Kart      int    `json:"kart"`
	Ticket    bool   `json:"ticket"`
}

type ContestResult struct {
	season.ContestDrive
	Crashes  int   `json:"crashes"`
	Boosters int   `json:"boosters"`
	Previous int64 `json:"previous"`
	Weekly   int   `json:"weekly"`
	Total    int   `json:"total"`
}

func (s *Store) contestKart(ctx context.Context, tx *sql.Tx, id string, kart, engine int, now int64) error {
	data, err := s.economyData()
	if err != nil {
		return err
	}
	item, ok := data.Catalog.ItemByKey(3, kart)
	if !ok || item.EngineGrade == nil || *item.EngineGrade != engine {
		return errContestKart
	}
	var profile string
	err = tx.QueryRowContext(ctx, "SELECT json FROM account_profiles WHERE account_id=? FOR UPDATE", id).Scan(&profile)
	if errors.Is(err, sql.ErrNoRows) {
		return errContestKart
	}
	if err != nil {
		return err
	}
	if _, current := equippedCharacterKart(profile); current != kart {
		return errContestKart
	}
	held, err := itemCount(ctx, tx, id, 3, kart, now)
	if err != nil {
		return err
	}
	if held <= 0 {
		return errContestKart
	}
	return nil
}

// Count by track and Beijing calendar day. Confirm the price category sent
// by the user before charging, even if another browser just took slot ten.
func (s *Store) EnterContest(ctx context.Context, id string, in ContestEntry, now int64) error {
	cfg := season.Contest(in.Season, now)
	if cfg == nil || in.Season != cfg.ID {
		return errSeasonAction
	}
	slot, ok := cfg.Slot(in.Week, in.Track)
	if !ok {
		return errInvalidTrack
	}
	return inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		l, err := s.lockLedger(ctx, tx, id, now)
		if err != nil {
			return err
		}
		prev := ContestEntry{RequestID: in.RequestID}
		var done bool
		err = tx.QueryRowContext(ctx, `SELECT season_id,week_id,track_id,kart_id,ticket,settled_at IS NOT NULL
    FROM contest_entries WHERE account_id=? AND request_id=? FOR UPDATE`, id, in.RequestID).Scan(&prev.Season, &prev.Week, &prev.Track, &prev.Kart, &prev.Ticket, &done)
		if err == nil {
			if prev != in || done {
				return errRequestIDReuse
			}
			return nil
		}
		if !errors.Is(err, sql.ErrNoRows) {
			return err
		}
		if !cfg.Open(now) || cfg.Week(now) != in.Week {
			return errSeasonClosed
		}
		if err = s.contestKart(ctx, tx, id, in.Kart, slot.Engine, now); err != nil {
			return err
		}
		used, err := exists(ctx, tx, `SELECT 1 FROM timeattack_runs WHERE account_id=? AND request_id=?
    UNION ALL SELECT 1 FROM timeattack_entries WHERE account_id=? AND request_id=? LIMIT 1`, id, in.RequestID, id, in.RequestID)
		if err != nil {
			return err
		}
		if used {
			return errRequestIDReuse
		}
		var count int
		err = tx.QueryRowContext(ctx, `SELECT COUNT(*) FROM contest_entries WHERE account_id=? AND season_id=? AND week_id=?
   AND track_id=? AND created_at>=?`, id, in.Season, in.Week, in.Track, season.DayStart(now, 0)).Scan(&count)
		if err != nil {
			return err
		}
		if (count >= cfg.Weeks[in.Week-1].Daily) != in.Ticket {
			return errPriceChanged
		}
		if in.Ticket {
			t := cfg.Ticket
			if _, err = consumeItem(ctx, tx, id, t.Category, t.ItemID, t.Count, now); err != nil {
				return err
			}
		} else {
			charged, err := l.add(economy.Lucci, -cfg.Fee, "competitive", in.RequestID, "")
			if err != nil {
				return err
			}
			if !charged {
				return errRequestIDReuse
			}
		}
		_, err = tx.ExecContext(ctx, `INSERT INTO contest_entries(account_id,request_id,season_id,week_id,track_id,kart_id,ticket,created_at)
    VALUES (?,?,?,?,?,?,?,?)`, id, in.RequestID, in.Season, in.Week, in.Track, in.Kart, in.Ticket, now)
		return err
	})
}

func settleContest(ctx context.Context, tx *sql.Tx, r TimeAttackRun, out *TimeAttackResult) error {
	var sid, w, kart int
	var at int64
	var track string
	var done bool
	err := tx.QueryRowContext(ctx, `SELECT season_id,week_id,track_id,kart_id,created_at,settled_at IS NOT NULL
  FROM contest_entries WHERE account_id=? AND request_id=? FOR UPDATE`, r.AccountID, r.RequestID).Scan(&sid, &w, &track, &kart, &at, &done)
	if errors.Is(err, sql.ErrNoRows) {
		return errNoRankedEntry
	}
	if err != nil {
		return err
	}
	cfg := season.Contest(sid, r.Now)
	if done || cfg == nil || cfg.ID != sid || track != r.TrackID || kart != r.Kart.ItemID || r.Kart.SystemKey != "" ||
		r.Speed != season.Competitive.Speed || r.Booster != 0 || len(r.Replay) == 0 {
		return errContestRun
	}
	if !cfg.Open(r.Now) || cfg.Week(r.Now) != w {
		return errSeasonClosed
	}
	t := season.Competitive.Tracks[track]
	if r.ElapsedMs <= 0 || r.ElapsedMs > 600000 || r.ElapsedMs < t.Time/3 || r.Now-at+TimeAttackTolerance < r.ElapsedMs ||
		r.Now-at > 20*60*1000 || r.BoosterCount < 0 || r.CrashCount < 0 || int64(r.BoosterCount) > r.ElapsedMs/300+3 {
		return errContestRun
	}
	if _, err = tx.ExecContext(ctx, `UPDATE contest_entries SET settled_at=? WHERE account_id=? AND request_id=?`, r.Now, r.AccountID, r.RequestID); err != nil {
		return err
	}
	drive := t.Score(r.ElapsedMs, r.CrashCount, r.BoosterCount)
	result := &ContestResult{ContestDrive: drive, Boosters: r.BoosterCount, Crashes: r.CrashCount}
	out.Contest = result
	var previous int
	err = tx.QueryRowContext(ctx, `SELECT points,elapsed_ms FROM contest_best WHERE season_id=? AND week_id=? AND account_id=? AND track_id=? FOR UPDATE`,
		sid, w, r.AccountID, track).Scan(&previous, &result.Previous)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return err
	}
	out.ModeBestMs = result.Previous
	out.ModeNewRecord = drive.Points > previous || (drive.Points == previous && r.ElapsedMs < result.Previous)
	if out.ModeNewRecord {
		out.ModeBestMs = r.ElapsedMs
		_, err = tx.ExecContext(ctx, `INSERT INTO contest_best(season_id,week_id,account_id,track_id,kart_id,elapsed_ms,points,crashes,boosters,updated_at,replay)
    VALUES(?,?,?,?,?,?,?,?,?,?,?) AS incoming ON DUPLICATE KEY UPDATE
    kart_id=incoming.kart_id,elapsed_ms=incoming.elapsed_ms,points=incoming.points,crashes=incoming.crashes,
    boosters=incoming.boosters,updated_at=incoming.updated_at,replay=incoming.replay`, sid, w, r.AccountID, track, kart, r.ElapsedMs, drive.Points, r.CrashCount, r.BoosterCount, r.Now, r.Replay)
		if err != nil {
			return err
		}
	}
	// A partial week is visible to its owner, but never enters either ranking.
	var tracks int
	var ms int64
	err = tx.QueryRowContext(ctx, `SELECT COUNT(*),SUM(points),SUM(elapsed_ms) FROM contest_best
    WHERE season_id=? AND week_id=? AND account_id=?`, sid, w, r.AccountID).Scan(&tracks, &result.Weekly, &ms)
	if err != nil {
		return err
	}
	complete := tracks == len(cfg.Weeks[w-1].Slots)
	update := func(week, score int) error {
		_, err := tx.ExecContext(ctx, `INSERT INTO contest_standings (season_id,week_id,account_id,points,elapsed_ms,updated_at)
   VALUES(?,?,?,?,?,?) AS incoming ON DUPLICATE KEY UPDATE points=incoming.points,elapsed_ms=incoming.elapsed_ms,updated_at=incoming.updated_at`,
			sid, week, r.AccountID, score, ms, r.Now)
		return err
	}
	if complete {
		result.Weekly += cfg.Bonus
		if out.ModeNewRecord {
			if err = update(w, result.Weekly); err != nil {
				return err
			}
		}
	}
	err = tx.QueryRowContext(ctx, `SELECT COALESCE(SUM(points),0),COALESCE(SUM(elapsed_ms),0) FROM contest_standings
  WHERE season_id=? AND week_id>0 AND account_id=?`, sid, r.AccountID).Scan(&result.Total, &ms)
	if err != nil {
		return err
	}
	if complete {
		if out.ModeNewRecord {
			if err = update(0, result.Total); err != nil {
				return err
			}
		}
		pos, err := contestPosition(ctx, tx, r.AccountID, sid, w)
		if err != nil {
			return err
		}
		out.Rank = pos.Rank
		out.TopTen = pos.Rank > 0 && pos.Rank <= 10
	}
	return seasonProgress(ctx, tx, r.AccountID, r.Now, season.Signal{Kind: "competitive", Grade: drive.Grade, Track: r.TrackID})
}

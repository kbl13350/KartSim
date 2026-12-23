package store

import (
	"context"
	"crypto/rand"
	"database/sql"
	"encoding/binary"
	"fmt"

	"kartsim/internal/data/season"
)

// A heartbeat can only account for an interval between two recent server
// timestamps. Multiple browser tabs advance the same clock.
func (s *Store) SeasonPulse(ctx context.Context, id string, now int64) (int, error) {
	ready := 0
	err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		ready = 0
		t, err := lockSeason(ctx, tx, id, now)
		if err != nil {
			return err
		}
		state := &t.state
		if state.LastPulse > now {
			return nil
		}
		last := state.LastPulse
		state.LastPulse = now
		day := season.DayStart(now, 0)
		if state.ReturnAt > 0 && season.Data.Back.Active(now) && state.ReturnDays < season.Data.Back.Days {
			k := fmt.Sprintf("returnDay.%d", day)
			if !state.Claimed[k] {
				state.Claimed[k] = true
				state.ReturnDays++
			}
		}
		for _, event := range season.Data.Online {
			start, end := event.Bounds(now)
			if last > 0 && now-last <= 90000 {
				delta := max(int64(0), min(now, end)-max(start, last))
				state.Online[event.ID] += delta
			}
			if event.Active(now) {
				ready += max(0, int(state.Online[event.ID]/int64(event.Minutes*60000))-state.OnlineClaims[event.ID])
			}
		}
		j := season.Data.Jackpot
		start, end := j.Bounds(now)
		if now >= start && now < end {
			var b [8]byte
			if _, err := rand.Read(b[:]); err != nil {
				return err
			}
			if _, err = tx.ExecContext(ctx, `INSERT INTO season_jackpot(event_id,draw_at,account_id,ticket) VALUES(?,?,?,?)
    ON DUPLICATE KEY UPDATE ticket=ticket`, j.ID, end, id, binary.BigEndian.Uint64(b[:])); err != nil {
				return err
			}
		}
		return t.save()
	})
	return ready, err
}

func (t *seasonTx) online(in SeasonAction, result *SeasonResult) error {
	for _, event := range season.Data.Online {
		if in.Index != event.ID {
			continue
		}
		if !event.Active(t.now) {
			return errSeasonClosed
		}
		s := &t.state
		if s.Online[event.ID] < int64((s.OnlineClaims[event.ID]+1)*event.Minutes*60000) {
			return errSeasonLocked
		}
		result.Stocks = event.Stocks
		result.Message = "在线有礼"
		s.OnlineClaims[event.ID]++
		return nil
	}
	return errSeasonAction
}

// FinishJackpots also catches up missed draws after a restart. Each day's
// randomly ordered roster, all rewards and the unique draw marker commit
// together. Every participant gets the base prize, the first ten also win.
func (s *Store) FinishJackpots(ctx context.Context, now int64) error {
	j := season.Data.Jackpot
	if now < j.From {
		return nil
	}
	for day := season.DayStart(j.From, 0); day < j.Until && day <= now; day += season.Day {
		_, end := j.Bounds(day)
		if now < end {
			continue
		}
		if err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
			res, err := tx.ExecContext(ctx, "INSERT IGNORE INTO season_draws(event_id,draw_at) VALUES(?,?)", j.ID, end)
			if err != nil {
				return err
			}
			if n, err := res.RowsAffected(); err != nil || n == 0 {
				return err
			}
			rows, err := tx.QueryContext(ctx, `SELECT account_id FROM season_jackpot WHERE event_id=? AND draw_at=? ORDER BY ticket,account_id FOR UPDATE`, j.ID, end)
			if err != nil {
				return err
			}
			defer rows.Close()
			var ids []string
			for rows.Next() {
				var id string
				if err = rows.Scan(&id); err != nil {
					return err
				}
				ids = append(ids, id)
			}
			if err = rows.Err(); err != nil {
				return err
			}
			for index, id := range ids {
				if _, err = tx.ExecContext(ctx, "UPDATE season_jackpot SET place=? WHERE event_id=? AND draw_at=? AND account_id=?", index+1, j.ID, end, id); err != nil {
					return err
				}
				if err = seasonStocks(ctx, tx, id, "season", "天降财神 · 参与奖励", j.All, now); err != nil {
					return err
				}
				if index < j.Winners {
					if err = seasonStocks(ctx, tx, id, "season", "天降财神 · 幸运大奖", j.Stocks, now); err != nil {
						return err
					}
				}
			}
			return nil
		}); err != nil {
			return err
		}
	}
	return nil
}

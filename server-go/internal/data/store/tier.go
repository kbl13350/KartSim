package store

import (
	"cmp"
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"slices"

	"kartsim/internal/data/season"
	"kartsim/internal/shared/competition"
)

type TierScore struct {
	MP       int  `json:"mp"`
	Peak     int  `json:"peak"`
	Games    int  `json:"games"`
	Finishes int  `json:"finishes"`
	Wins     int  `json:"wins"`
	Streak   int  `json:"streak"`
	Delta    int  `json:"delta"`
	Rank     int  `json:"rank"`
	Claimed  bool `json:"claimed"`
}
type TierRider struct {
	Kart  int    `json:"kart"`
	Club  string `json:"club"`
	Mark  int    `json:"mark"`
	Frame int    `json:"frame"`
	Name  string `json:"name"`
	MP    int    `json:"mp"`
	Peak  int    `json:"peak"`
	Wins  int    `json:"wins"`
	Me    bool   `json:"me"`
}
type TierBoard struct {
	Total    int         `json:"total"`
	Now      int64       `json:"now"`
	ID       int         `json:"id"`
	Open     bool        `json:"open"`
	Eligible bool        `json:"eligible"`
	Score    TierScore   `json:"score"`
	Rows     []TierRider `json:"rows"`
}
type TierReceipt struct {
	Season int   `json:"season"`
	Rank   int   `json:"rank"`
	Stocks []int `json:"stocks"`
}

func initialMP(ctx context.Context, q queryer, id string, s *competition.TierSeason) (int, error) {
	var previous int
	err := q.QueryRowContext(ctx, "SELECT mp FROM tier_scores WHERE account_id=? AND season_id=? AND finishes>0", id, s.Previous).Scan(&previous)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return 0, err
	}
	return competition.InitialTierMP(previous), nil
}

// TierRating is used by the global lobby. The client cannot submit an MP value.
func (s *Store) TierRating(ctx context.Context, id string, seasonID int) (int, error) {
	cfg := competition.TierByID(seasonID)
	if cfg == nil {
		return 0, errSeasonAction
	}
	var mp int
	err := s.db.QueryRowContext(ctx, "SELECT mp FROM tier_scores WHERE account_id=? AND season_id=?", id, seasonID).Scan(&mp)
	if errors.Is(err, sql.ErrNoRows) {
		return initialMP(ctx, s.db, id, cfg)
	}
	return mp, err
}

func settleTier(ctx context.Context, tx *sql.Tx, in Settlement) (bool, error) {
	cfg := competition.TierByID(in.TierSeason)
	if !in.SeasonVerified || len(in.Results) != competition.TierSize || !cfg.Open(in.TierAt) || cfg.Mode != in.Gameplay ||
		in.Team || !cfg.Game().HasTrack(in.TrackID) || in.CreatedAt < in.TierAt || in.CreatedAt >= cfg.Reward.From ||
		in.ReceivedAt >= cfg.Reward.From {
		return false, nil
	}
	order := slices.Clone(in.Results)
	slices.SortFunc(order, func(a, b SettledResult) int { return cmp.Compare(a.AccountID, b.AccountID) })
	ranks := map[int]bool{}
	finishers := 0
	for i, r := range order {
		if r.AccountID == "" || (i > 0 && order[i-1].AccountID == r.AccountID) || r.Rank < 1 || r.Rank > len(order) || ranks[r.Rank] ||
			!competition.ValidTierKart(r.Kart) {
			return false, nil
		}
		ranks[r.Rank] = true
		if r.ElapsedMs != nil {
			if *r.ElapsedMs <= 0 {
				return false, nil
			}
			finishers++
		}
	}
	if finishers == 0 {
		return false, nil
	}
	field := make([]competition.TierResult, len(order))
	scores := make([]TierScore, len(order))
	removed := make([]bool, len(order))
	for i, r := range order {
		// Keep a delayed result in the field for the other racers' MP,
		// but do not recreate the deleted rider's score or prizes.
		ok, err := exists(ctx, tx, "SELECT 1 FROM accounts WHERE id=? AND password_hash<>? FOR SHARE", r.AccountID, deletedPassword)
		if err != nil {
			return false, err
		}
		if !ok {
			removed[i] = true
			field[i] = competition.TierResult{MP: competition.InitialTierMP(0), Rank: r.Rank, Finished: r.ElapsedMs != nil}
			continue
		}
		mp, err := initialMP(ctx, tx, r.AccountID, cfg)
		if err != nil {
			return false, err
		}
		if _, err = tx.ExecContext(ctx, `INSERT INTO tier_scores(account_id,season_id,mp,updated_at) VALUES(?,?,?,?)
     ON DUPLICATE KEY UPDATE season_id=season_id`, r.AccountID, cfg.ID, mp, in.CreatedAt); err != nil {
			return false, err
		}
		score := &scores[i]
		if err = tx.QueryRowContext(ctx, `SELECT mp,peak,games,finishes,wins,streak FROM tier_scores
     WHERE account_id=? AND season_id=? FOR UPDATE`, r.AccountID, cfg.ID).Scan(&score.MP, &score.Peak, &score.Games, &score.Finishes, &score.Wins, &score.Streak); err != nil {
			return false, err
		}
		field[i] = competition.TierResult{MP: score.MP, Games: score.Games, Rank: r.Rank, Streak: score.Streak, Finished: r.ElapsedMs != nil}
	}
	for i, r := range order {
		if removed[i] {
			continue
		}
		score := scores[i]
		next := max(0, score.MP+competition.TierChange(field[i], field))
		score.Delta = next - score.MP
		score.MP = next
		score.Games++
		if r.Rank == 1 && field[i].Finished {
			score.Wins++
			score.Streak++
		} else {
			score.Streak = 0
		}
		if field[i].Finished {
			score.Finishes++
		}
		// Placement races use the boosted gain. Reveal the initial grade and
		// unlock the first set of milestones once placement is complete.
		if score.Games >= competition.Tiers.Formula.PT.Count && score.Finishes > 0 {
			prior := len(competition.Tiers.Grades) + 1
			if score.Peak != 0 {
				prior = competition.TierGrade(score.Peak)
			}
			score.Peak = max(1, score.Peak, next)
			if grade := competition.TierGrade(score.Peak); grade < prior {
				grants := []int{}
				for g := prior - 1; g >= grade; g-- {
					grants = append(grants, season.Tier.Prizes[cfg.ID].Levels[g-1].Reach)
				}
				if err := rewardStocks(ctx, tx, r.AccountID, "tier", cfg.Game().Name+" · 段位达成", grants, season.Tier.Rewards, in.CreatedAt); err != nil {
					return false, err
				}
			}
		}
		if _, err := tx.ExecContext(ctx, `UPDATE tier_scores SET games=?,finishes=?,wins=?,streak=?,mp=?,peak=?,last_delta=?,last_kart=?,updated_at=?
    WHERE account_id=? AND season_id=?`, score.Games, score.Finishes, score.Wins, score.Streak, score.MP, score.Peak, score.Delta, r.Kart, in.CreatedAt, r.AccountID, cfg.ID); err != nil {
			return false, err
		}
	}
	return true, nil
}
func tierRank(ctx context.Context, q queryer, id string, sid int) (int, error) {
	var rank int
	err := q.QueryRowContext(ctx, `SELECT COUNT(*)+1 FROM tier_scores p JOIN tier_scores me ON me.season_id=p.season_id
 WHERE me.account_id=? AND me.season_id=? AND p.peak>0 AND
 (p.mp>me.mp OR (p.mp=me.mp AND p.wins>me.wins) OR
 (p.mp=me.mp AND p.wins=me.wins AND (p.updated_at<me.updated_at OR (p.updated_at=me.updated_at AND p.account_id<me.account_id))))`, id, sid).Scan(&rank)
	return rank, err
}
func (s *Store) TierView(ctx context.Context, id string, sid int, now int64) (TierBoard, error) {
	cfg := competition.TierByID(sid)
	if cfg == nil {
		return TierBoard{}, errSeasonAction
	}
	board := TierBoard{Now: now, ID: sid, Open: cfg.Open(now), Rows: []TierRider{}}
	me := &board.Score
	tx, err := s.db.BeginTx(ctx, &sql.TxOptions{ReadOnly: true, Isolation: sql.LevelRepeatableRead})
	if err != nil {
		return board, err
	}
	defer tx.Rollback()
	err = tx.QueryRowContext(ctx, `SELECT games,finishes,wins,streak,mp,peak,last_delta,claim_json IS NOT NULL FROM tier_scores
  WHERE account_id=? AND season_id=?`, id, sid).Scan(&me.Games, &me.Finishes, &me.Wins, &me.Streak, &me.MP, &me.Peak, &me.Delta, &me.Claimed)
	if errors.Is(err, sql.ErrNoRows) {
		me.MP, err = initialMP(ctx, tx, id, cfg)
	}
	if err != nil {
		return board, err
	}
	if me.Peak > 0 {
		me.Rank, err = tierRank(ctx, tx, id, sid)
		if err != nil {
			return board, err
		}
		board.Eligible = cfg.Reward.Contains(now) && !me.Claimed
	}
	if err = tx.QueryRowContext(ctx, "SELECT COUNT(*) FROM tier_scores WHERE season_id=? AND peak>0", sid).Scan(&board.Total); err != nil {
		return board, err
	}
	rows, err := tx.QueryContext(ctx, `SELECT a.nickname,t.mp,t.peak,t.wins,t.account_id=?,t.last_kart,COALESCE(c.name,''),COALESCE(c.mark,0),COALESCE(c.frame,0)
  FROM tier_scores t JOIN accounts a ON a.id=t.account_id
  LEFT JOIN club_members m ON m.account_id=t.account_id LEFT JOIN clubs c ON c.id=m.club_id
  WHERE t.season_id=? AND t.peak>0 ORDER BY t.mp DESC,t.wins DESC,t.updated_at,t.account_id LIMIT 100`, id, sid)
	if err != nil {
		return board, err
	}
	defer rows.Close()
	for rows.Next() {
		var r TierRider
		if err = rows.Scan(&r.Name, &r.MP, &r.Peak, &r.Wins, &r.Me, &r.Kart, &r.Club, &r.Mark, &r.Frame); err != nil {
			return board, err
		}
		board.Rows = append(board.Rows, r)
	}
	if err = rows.Err(); err != nil {
		return board, err
	}
	return board, tx.Commit()
}
func (s *Store) TierClaim(ctx context.Context, id string, sid int, now int64) (TierReceipt, error) {
	var result TierReceipt
	cfg := competition.TierByID(sid)
	if cfg == nil {
		return result, errSeasonAction
	}
	err := inEconomyTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		var peak int
		var raw sql.NullString
		err := tx.QueryRowContext(ctx, "SELECT peak,claim_json FROM tier_scores WHERE account_id=? AND season_id=? FOR UPDATE", id, sid).Scan(&peak, &raw)
		if errors.Is(err, sql.ErrNoRows) {
			return errSeasonLocked
		}
		if err != nil {
			return err
		}
		if raw.Valid {
			return json.Unmarshal([]byte(raw.String), &result)
		}
		if peak == 0 {
			return errSeasonLocked
		}
		if !cfg.Reward.Contains(now) {
			return errSeasonClosed
		}
		rank, err := tierRank(ctx, tx, id, sid)
		if err != nil {
			return err
		}
		result = TierReceipt{Season: sid, Rank: rank, Stocks: season.Tier.Prizes[sid].SeasonReward(peak, rank)}
		if err = rewardStocks(ctx, tx, id, "tier", cfg.Game().Name+" · 赛季结算", result.Stocks, season.Tier.Rewards, now); err != nil {
			return err
		}
		encoded, err := json.Marshal(result)
		if err != nil {
			return err
		}
		_, err = tx.ExecContext(ctx, "UPDATE tier_scores SET claim_json=? WHERE account_id=? AND season_id=?", encoded, id, sid)
		return err
	})
	return result, err
}

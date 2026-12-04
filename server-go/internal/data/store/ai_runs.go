package store

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"errors"
	"net/http"
	"strings"

	"kartsim/internal/data/airuns"
	"kartsim/internal/shared/apierr"
)

var ErrAIRunMissing = apierr.New(http.StatusNotFound, "AI_RUN_NOT_FOUND")
var ErrAIRunConflict = apierr.New(http.StatusConflict, "AI_RUN_CONFLICT")

type AIRun struct {
	ID        int64  `json:"id"`
	AccountID string `json:"accountId"`
	Nickname  string `json:"nickname"`
	Filename  string `json:"filename"`
	airuns.Config
	TrackName      string `json:"trackName"`
	KartName       string `json:"kartName"`
	Status         string `json:"status"`
	ElapsedMs      int    `json:"elapsedMs"`
	RunMs          int    `json:"runMs"`
	RuntimeVersion string `json:"runtimeVersion"`
	HasReplay      bool   `json:"hasReplay"`
	CreatedAt      int64  `json:"createdAt"`
	Rank           int    `json:"rank"`
	Self           bool   `json:"self"`
}

const aiColumns = `r.id, r.account_id, a.nickname, r.filename, r.track_id, r.kart_id, r.laps, r.speed, r.booster,
 r.start_slot, r.duration_ms, r.kart_name, r.status, r.elapsed_ms, r.run_ms, r.runtime_version, r.ksv IS NOT NULL, r.created_at`

func scanAIRun(s interface{ Scan(...any) error }) (AIRun, error) {
	var r AIRun
	err := s.Scan(&r.ID, &r.AccountID, &r.Nickname, &r.Filename, &r.TrackID, &r.KartID, &r.Laps, &r.Speed,
		&r.Booster, &r.StartSlot, &r.DurationMs, &r.KartName, &r.Status, &r.ElapsedMs, &r.RunMs,
		&r.RuntimeVersion, &r.HasReplay, &r.CreatedAt)
	if errors.Is(err, sql.ErrNoRows) {
		err = ErrAIRunMissing
	}
	return r, err
}

func (s *Store) AIRun(ctx context.Context, id int64) (AIRun, error) {
	return scanAIRun(s.db.QueryRowContext(ctx, "SELECT "+aiColumns+" FROM ai_runs r JOIN accounts a ON a.id=r.account_id WHERE r.id=?", id))
}

func digestAI(data []byte) string { h := sha256.Sum256(data); return hex.EncodeToString(h[:]) }

func (s *Store) CreateAIRun(ctx context.Context, accountID, requestID, filename, kartName string, config airuns.Config, source []byte, now int64) (AIRun, error) {
	hash := digestAI(source)
	_, err := s.db.ExecContext(ctx, `INSERT INTO ai_runs(account_id, request_id, filename, track_id, kart_id, kart_name,
 laps, speed, booster, start_slot, duration_ms, source_hash, source, created_at)
 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON DUPLICATE KEY UPDATE id=id`,
		accountID, requestID, filename, config.TrackID, config.KartID, kartName, config.Laps, config.Speed,
		config.Booster, config.StartSlot, config.DurationMs, hash, source, now)
	if err != nil {
		return AIRun{}, err
	}
	var id int64
	var existing string
	err = s.db.QueryRowContext(ctx, "SELECT id,source_hash FROM ai_runs WHERE account_id=? AND request_id=?", accountID, requestID).Scan(&id, &existing)
	if err != nil {
		return AIRun{}, err
	}
	if hash != existing {
		return AIRun{}, ErrAIRunConflict
	}
	run, err := s.AIRun(ctx, id)
	if err != nil {
		return AIRun{}, err
	}
	if run.Config != config {
		return AIRun{}, ErrAIRunConflict
	}
	return run, nil
}

type AIRunFilter struct {
	TrackID, AccountID, Status           string
	Laps, Speed, Booster, Page, PageSize int
}

func (s *Store) AIRuns(ctx context.Context, f AIRunFilter) ([]AIRun, int, error) {
	clauses := []string{"1=1"}
	args := []any{}
	add := func(clause string, v any) { clauses = append(clauses, clause); args = append(args, v) }
	if f.TrackID != "" {
		add("track_id=?", f.TrackID)
	}
	if f.Laps >= 0 {
		add("laps=?", f.Laps)
	}
	if f.Speed >= 0 {
		add("speed=?", f.Speed)
	}
	if f.Booster >= 0 {
		add("booster=?", f.Booster)
	}
	if f.Status != "" {
		add("status=?", f.Status)
	}
	where := strings.Join(clauses, " AND ")
	// Rank within the race's configuration across ALL uploads, including when browsing one's own files.
	from := ` FROM (SELECT ai_runs.*, ROW_NUMBER() OVER (PARTITION BY track_id,laps,speed,booster,status
 ORDER BY elapsed_ms,created_at,id) AS place FROM ai_runs WHERE ` + where + `) r JOIN accounts a ON a.id=r.account_id`
	if f.AccountID != "" {
		from += " WHERE r.account_id=?"
		args = append(args, f.AccountID)
	}
	total, err := s.count(ctx, "SELECT COUNT(*)"+from, args)
	if err != nil {
		return nil, 0, err
	}
	list := []AIRun{}
	args = append(args, f.PageSize, (f.Page-1)*f.PageSize)
	err = s.queryRows(ctx, "SELECT "+aiColumns+`, CASE WHEN r.status='finished' THEN r.place ELSE 0 END`+from+
		` ORDER BY (r.status='finished') DESC, CASE WHEN r.status='finished' THEN r.elapsed_ms ELSE 0 END, r.created_at, r.id LIMIT ? OFFSET ?`, args,
		func(rows *sql.Rows) error {
			var r AIRun
			err := rows.Scan(&r.ID, &r.AccountID, &r.Nickname, &r.Filename, &r.TrackID, &r.KartID, &r.Laps, &r.Speed,
				&r.Booster, &r.StartSlot, &r.DurationMs, &r.KartName, &r.Status, &r.ElapsedMs, &r.RunMs,
				&r.RuntimeVersion, &r.HasReplay, &r.CreatedAt, &r.Rank)
			list = append(list, r)
			return err
		})
	return list, total, err
}

type AIRunResult struct {
	Status         string `json:"status"`
	ElapsedMs      int    `json:"elapsedMs"`
	RunMs          int    `json:"runMs"`
	RuntimeVersion string `json:"runtimeVersion"`
}

// Only pending rows can be completed; the hash makes ambiguous network retries safe.
func (s *Store) CompleteAIRun(ctx context.Context, id int64, owner string, result AIRunResult, ksv []byte) (AIRun, error) {
	hash := digestAI(append([]byte(result.Status+"\n"+result.RuntimeVersion+"\n"), ksv...))
	res, err := s.db.ExecContext(ctx, `UPDATE ai_runs SET status=?,elapsed_ms=?,run_ms=?,runtime_version=?,ksv=?,result_hash=?
 WHERE id=? AND account_id=? AND status='pending'`, result.Status, result.ElapsedMs, result.RunMs, result.RuntimeVersion, ksv, hash, id, owner)
	if err != nil {
		return AIRun{}, err
	}
	if n, _ := res.RowsAffected(); n == 0 {
		var existing string
		var elapsed, run int
		err = s.db.QueryRowContext(ctx, "SELECT result_hash,elapsed_ms,run_ms FROM ai_runs WHERE id=? AND account_id=?", id, owner).Scan(&existing, &elapsed, &run)
		if errors.Is(err, sql.ErrNoRows) {
			return AIRun{}, ErrAIRunMissing
		}
		if err != nil {
			return AIRun{}, err
		}
		if hash != existing || elapsed != result.ElapsedMs || run != result.RunMs {
			return AIRun{}, ErrAIRunConflict
		}
	}
	return s.AIRun(ctx, id)
}

func (s *Store) AIRunFile(ctx context.Context, id int64, replay bool) ([]byte, string, error) {
	column, hash := "source", "source_hash"
	if replay {
		column, hash = "ksv", "result_hash"
	}
	var data []byte
	var digest string
	err := s.db.QueryRowContext(ctx, "SELECT "+column+","+hash+" FROM ai_runs WHERE id=?", id).Scan(&data, &digest)
	if errors.Is(err, sql.ErrNoRows) || (err == nil && len(data) == 0) {
		return nil, "", ErrAIRunMissing
	}
	return data, digest, err
}

func (s *Store) DeleteAIRun(ctx context.Context, id int64, owner string) error {
	res, err := s.db.ExecContext(ctx, "DELETE FROM ai_runs WHERE id=? AND account_id=?", id, owner)
	if err != nil {
		return err
	}
	if n, _ := res.RowsAffected(); n == 0 {
		return ErrAIRunMissing
	}
	return nil
}

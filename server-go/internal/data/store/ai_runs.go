package store

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"strings"

	"kartsim/internal/data/airuns"
	"kartsim/internal/shared/apierr"
)

var ErrAIRunMissing = apierr.New(http.StatusNotFound, "AI_RUN_NOT_FOUND")
var ErrAIRunConflict = apierr.New(http.StatusConflict, "AI_RUN_CONFLICT")

// ErrAIRunDuplicate refuses a 指法 that is already uploaded. Its body says
// whether the record in the way is the caller's own ("self").
var ErrAIRunDuplicate = apierr.New(http.StatusConflict, "AI_RUN_DUPLICATE")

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

// Use the same projection for the one-off migration and new uploads. The
// source and replay bytes are only fetched by ID, never copied into the board.
const insertAIEntries = `INSERT INTO ai_run_entries
 (id,account_id,filename,track_id,kart_id,kart_name,laps,speed,booster,start_slot,duration_ms,
  status,elapsed_ms,run_ms,runtime_version,has_replay,created_at)
 SELECT r.id,r.account_id,r.filename,r.track_id,r.kart_id,r.kart_name,r.laps,r.speed,r.booster,
  r.start_slot,r.duration_ms,r.status,r.elapsed_ms,r.run_ms,r.runtime_version,r.ksv IS NOT NULL,r.created_at
 FROM ai_runs r`

const aiColumns = `r.id, r.account_id, a.nickname, r.filename, r.track_id, r.kart_id, r.laps, r.speed, r.booster,
 r.start_slot, r.duration_ms, r.kart_name, r.status, r.elapsed_ms, r.run_ms, r.runtime_version, r.has_replay, r.created_at`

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
	return scanAIRun(s.db.QueryRowContext(ctx, "SELECT "+aiColumns+" FROM ai_run_entries r JOIN accounts a ON a.id=r.account_id WHERE r.id=?", id))
}

func digestAI(data []byte) string { h := sha256.Sum256(data); return hex.EncodeToString(h[:]) }

// CreateAIRun saves an upload, unless the same 指法 is already there: a record
// of any account with the same key timeline in the same race (airuns.InputHash)
// that is pending, finished or unfinished. A cancelled record never ran to its
// end and does not count, and a deleted one is gone. A retry of a saved request
// answers with its record.
// CreateAIRun returns whether this request inserted a new pending row.
// Callers retire affected cached pages even if the post-commit read fails.
func (s *Store) CreateAIRun(ctx context.Context, accountID, requestID, filename, kartName string, config airuns.Config, keys airuns.Keys, source []byte, now int64) (AIRun, bool, error) {
	hash, input := digestAI(source), airuns.InputHash(config, keys)
	var id int64
	var inserted bool
	// Uploads of one 指法 take turns, so the check and the insert cannot interleave.
	err := withNamedLock(ctx, s.db, "kartsim_ai_input_"+input[:32], lockWait, func(conn *sql.Conn) error {
		saved := func() error {
			var existing string
			err := conn.QueryRowContext(ctx, "SELECT id,source_hash FROM ai_runs WHERE account_id=? AND request_id=?", accountID, requestID).Scan(&id, &existing)
			if err == nil && hash != existing {
				err = ErrAIRunConflict
			}
			return err
		}
		if err := saved(); !errors.Is(err, sql.ErrNoRows) {
			return err
		}
		if err := fillAIInputHashes(ctx, conn, config); err != nil {
			return err
		}
		var holder string
		err := conn.QueryRowContext(ctx, `SELECT account_id FROM ai_runs WHERE input_hash=? AND status<>'cancelled'
 ORDER BY account_id=? DESC, id LIMIT 1`, input, accountID).Scan(&holder)
		if err == nil {
			return ErrAIRunDuplicate.With(map[string]any{"self": holder == accountID})
		}
		if !errors.Is(err, sql.ErrNoRows) {
			return err
		}
		// The request key still decides between two different files sent under one request id.
		err = inTx(ctx, s.db, conn, func(tx *sql.Tx) error {
			res, err := tx.ExecContext(ctx, `INSERT INTO ai_runs(account_id, request_id, filename, track_id, kart_id, kart_name,
 laps, speed, booster, start_slot, duration_ms, source_hash, input_hash, source, created_at)
 VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`,
				accountID, requestID, filename, config.TrackID, config.KartID, kartName, config.Laps, config.Speed,
				config.Booster, config.StartSlot, config.DurationMs, hash, input, source, now)
			if _, duplicate := duplicateKey(err); duplicate {
				// Another input may have won this account's request ID.
				// Re-read and compare its digest after this transaction.
				return nil
			}
			if err != nil {
				return err
			}
			inserted = true
			id, err = res.LastInsertId()
			if err != nil {
				return err
			}
			_, err = tx.ExecContext(ctx, insertAIEntries+" WHERE r.id=?", id)
			return err
		})
		if err != nil || inserted {
			return err
		}
		return saved()
	})
	if err != nil {
		return AIRun{}, inserted, err
	}
	run, err := s.AIRun(ctx, id)
	if err != nil {
		return AIRun{}, inserted, err
	}
	if run.Config != config {
		return AIRun{}, inserted, ErrAIRunConflict
	}
	return run, inserted, nil
}

// fillAIInputHashes gives the uploads saved before input_hash existed theirs.
// Only one in the same race and of the same length can be the 指法 now being
// uploaded, so only those are read, each once.
func fillAIInputHashes(ctx context.Context, conn *sql.Conn, c airuns.Config) error {
	rows, err := conn.QueryContext(ctx, `SELECT id FROM ai_runs WHERE input_hash='' AND track_id=? AND kart_id=? AND laps=? AND speed=?
 AND booster=? AND start_slot=? AND duration_ms=?`, c.TrackID, c.KartID, c.Laps, c.Speed, c.Booster, c.StartSlot, c.DurationMs)
	if err != nil {
		return err
	}
	var ids []int64
	for rows.Next() {
		var id int64
		if err = rows.Scan(&id); err != nil {
			break
		}
		ids = append(ids, id)
	}
	if err == nil {
		err = rows.Err()
	}
	if closeErr := rows.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	for _, id := range ids {
		var source []byte
		err = conn.QueryRowContext(ctx, "SELECT source FROM ai_runs WHERE id=?", id).Scan(&source)
		if errors.Is(err, sql.ErrNoRows) {
			continue
		}
		if err != nil {
			return err
		}
		// A file today's rules no longer read matches no upload; its own name keeps it from being read again.
		value := fmt.Sprintf("unreadable-%d", id)
		if _, keys, parseErr := airuns.ParseKeys(source); parseErr == nil {
			value = airuns.InputHash(c, keys)
		}
		if _, err = conn.ExecContext(ctx, "UPDATE ai_runs SET input_hash=? WHERE id=? AND input_hash=''", value, id); err != nil {
			return err
		}
	}
	return nil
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
	owner := ""
	if f.AccountID != "" {
		owner = " AND account_id=?"
		args = append(args, f.AccountID)
	}
	// A full public board is an ordered slice of idx_ai_entry_rank. The
	// page offset already gives the global position; no window is needed.
	offset := (f.Page - 1) * f.PageSize
	direct := f.Status == "finished" && f.TrackID != "" && f.Laps >= 0 && f.Speed >= 0 && f.Booster >= 0 && f.AccountID == ""
	var page string
	switch {
	case direct:
		page = "SELECT id,0 AS place FROM ai_run_entries WHERE " + where + " ORDER BY elapsed_ms,created_at,id LIMIT ? OFFSET ?"
	case f.Status != "" && f.Status != "finished":
		page = "SELECT id,0 AS place FROM ai_run_entries WHERE " + where + owner + " ORDER BY created_at,id LIMIT ? OFFSET ?"
	default:
		// Rank before filtering by owner. Keep the window narrow, then
		// resolve display columns and nicknames for at most one page.
		page = `SELECT id,place FROM (
 SELECT id,account_id,status,elapsed_ms,created_at,
   CASE WHEN status='finished' THEN ROW_NUMBER() OVER (
     PARTITION BY track_id,laps,speed,booster,status ORDER BY elapsed_ms,created_at,id
   ) ELSE 0 END AS place FROM ai_run_entries WHERE ` + where +
			`) ranked WHERE 1=1` + owner + ` ORDER BY (status='finished') DESC,
 CASE WHEN status='finished' THEN elapsed_ms ELSE 0 END,created_at,id LIMIT ? OFFSET ?`
	}
	query := "SELECT " + aiColumns + `, p.place FROM (` + page + `) p
 JOIN ai_run_entries r ON r.id=p.id JOIN accounts a ON a.id=r.account_id
 ORDER BY (r.status='finished') DESC, CASE WHEN r.status='finished' THEN r.elapsed_ms ELSE 0 END,r.created_at,r.id`
	list := []AIRun{}
	var total int
	err := inTxOptions(ctx, s.db, nil, &sql.TxOptions{Isolation: sql.LevelRepeatableRead, ReadOnly: true}, func(tx *sql.Tx) error {
		if err := tx.QueryRowContext(ctx, "SELECT COUNT(*) FROM ai_run_entries WHERE "+where+owner, args...).Scan(&total); err != nil {
			return err
		}
		if offset >= total {
			return nil
		}
		rows, err := tx.QueryContext(ctx, query, append(args, f.PageSize, offset)...)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var r AIRun
			if err := rows.Scan(&r.ID, &r.AccountID, &r.Nickname, &r.Filename, &r.TrackID, &r.KartID, &r.Laps, &r.Speed,
				&r.Booster, &r.StartSlot, &r.DurationMs, &r.KartName, &r.Status, &r.ElapsedMs, &r.RunMs,
				&r.RuntimeVersion, &r.HasReplay, &r.CreatedAt, &r.Rank); err != nil {
				return err
			}
			if direct {
				r.Rank = offset + len(list) + 1
			}
			list = append(list, r)
		}
		return rows.Err()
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
// The bool distinguishes a state change from an idempotent retry.
func (s *Store) CompleteAIRun(ctx context.Context, id int64, owner string, result AIRunResult, ksv []byte) (AIRun, bool, error) {
	hash := digestAI(append([]byte(result.Status+"\n"+result.RuntimeVersion+"\n"), ksv...))
	var changed bool
	err := inTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		res, err := tx.ExecContext(ctx, `UPDATE ai_runs SET status=?,elapsed_ms=?,run_ms=?,runtime_version=?,ksv=?,result_hash=?
 WHERE id=? AND account_id=? AND status='pending'`, result.Status, result.ElapsedMs, result.RunMs, result.RuntimeVersion, ksv, hash, id, owner)
		if err != nil {
			return err
		}
		n, err := res.RowsAffected()
		if err != nil {
			return err
		}
		if n == 0 {
			var existing string
			var elapsed, run int
			err = tx.QueryRowContext(ctx, "SELECT result_hash,elapsed_ms,run_ms FROM ai_runs WHERE id=? AND account_id=?", id, owner).Scan(&existing, &elapsed, &run)
			if errors.Is(err, sql.ErrNoRows) {
				return ErrAIRunMissing
			}
			if err != nil {
				return err
			}
			if hash != existing || elapsed != result.ElapsedMs || run != result.RunMs {
				return ErrAIRunConflict
			}
			return nil
		}
		changed = true
		res, err = tx.ExecContext(ctx, `UPDATE ai_run_entries SET status=?,elapsed_ms=?,run_ms=?,runtime_version=?,has_replay=? WHERE id=?`,
			result.Status, result.ElapsedMs, result.RunMs, result.RuntimeVersion, ksv != nil, id)
		if err != nil {
			return err
		}
		if n, err = res.RowsAffected(); err != nil {
			return err
		}
		if n != 1 {
			return fmt.Errorf("AI leaderboard entry missing for run %d", id)
		}
		return nil
	})
	if err != nil {
		return AIRun{}, changed, err
	}
	run, err := s.AIRun(ctx, id)
	return run, changed, err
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

// Return the locked row's actual state for cache invalidation. A result may
// arrive concurrently with the delete. The FK removes the matching entry.
func (s *Store) DeleteAIRun(ctx context.Context, id int64, owner string) (track, status string, err error) {
	err = inTx(ctx, s.db, nil, func(tx *sql.Tx) error {
		err := tx.QueryRowContext(ctx, "SELECT track_id,status FROM ai_runs WHERE id=? AND account_id=? FOR UPDATE", id, owner).Scan(&track, &status)
		if errors.Is(err, sql.ErrNoRows) {
			return ErrAIRunMissing
		}
		if err != nil {
			return err
		}
		_, err = tx.ExecContext(ctx, "DELETE FROM ai_runs WHERE id=? AND account_id=?", id, owner)
		return err
	})
	return
}

package store

import (
	"context"
	"database/sql"
	"fmt"

	"kartsim/internal/data/quest"
	"kartsim/internal/data/season"
	"kartsim/internal/shared/competition"
)

// The CN mission tooltip requires driving a minimum distance, but the
// numeric cutoff isn't in the table. Use 100 m of bounded route progress
// for unfinished circuit races. Arena results count only at the time limit.
func rotationAwards(ctx context.Context, tx *sql.Tx, in Settlement, r SettledResult, result quest.Race) error {
	m := competition.Special(in.Gameplay)
	if m == nil || m.Channel != competition.RotationChannel || r.Left || r.Rank < 1 || r.Rank > 8 ||
		(!result.Finished && (competition.IsFlag(in.Gameplay) || result.Meters < 100)) {
		return nil
	}
	t, err := lockSeason(ctx, tx, r.AccountID, in.CreatedAt)
	if err != nil {
		return err
	}
	day := season.DayStart(in.CreatedAt, 0)
	for i, task := range m.Tasks {
		key := fmt.Sprintf("rotation.%d.%d.%d", day, m.ID, i)
		if t.state.Progress[key] >= int64(task.Limit) {
			continue
		}
		switch task.Type {
		case 1, 4:
		case 2:
			if !result.Finished {
				continue
			}
		case 3:
			if !result.Won {
				continue
			}
		case 5:
			if !result.Finished || r.Rank > task.Rank {
				continue
			}
		default:
			continue
		}
		title := fmt.Sprintf("%s · 任务%d", m.Name, i+1)
		if task.Stock > 0 {
			if err := rewardStocks(ctx, tx, r.AccountID, "rotation", title, []int{task.Stock}, season.Rotation.Rewards, in.CreatedAt); err != nil {
				return err
			}
		}
		entries := []RewardBoxEntry{
			{Source: "rotation", Message: title, Name: "RP", Currency: "rp", Count: task.RP},
			{Source: "rotation", Message: title, Name: "金币", Currency: "lucci", Count: task.Lucci},
		}
		if err := addRewardBox(ctx, tx, r.AccountID, entries, in.CreatedAt); err != nil {
			return err
		}
		t.state.Progress[key]++
	}
	return t.save()
}

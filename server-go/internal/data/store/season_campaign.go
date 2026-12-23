package store

import (
	"fmt"
	"kartsim/internal/data/economy"
	"kartsim/internal/data/season"
	"kartsim/internal/shared/apierr"
	"kartsim/internal/shared/rewards"
	"net/http"
	"time"
)

type CampaignRun struct {
	Key        string `json:"key"`
	Team       int    `json:"team"`
	Track      string `json:"track"`
	Difficulty int    `json:"difficulty"`
	Level      int    `json:"level"`
	Start      int64  `json:"start"`
}
type CampaignInput struct {
	Team       int    `json:"team,omitempty"`
	Track      string `json:"track"`
	Difficulty int    `json:"difficulty,omitempty"`
	Laps       int    `json:"laps,omitempty"`
	Elapsed    int64  `json:"elapsedMs,omitempty"`
	// Opponents first, then allies. Zero means the racer had not yet arrived.
	Times []int64 `json:"times,omitempty"`
}

var errCampaignResult = apierr.New(http.StatusConflict, "INVALID_CAMPAIGN_RESULT")

func (t *seasonTx) campaign(in SeasonAction, l *ledger, out *SeasonResult) error {
	b := in.Battle
	if b == nil {
		return errSeasonAction
	}
	d := season.Data.Campaign
	s := &t.state
	course := d.Course(b.Track)
	if course == nil {
		return errSeasonAction
	}
	if in.Action == "campaignStart" {
		team := d.Team(b.Team)
		if team == nil || b.Difficulty < 0 || b.Difficulty >= len(d.Factors) {
			return errSeasonAction
		}
		if !team.Active(t.now) {
			return errSeasonClosed
		}
		s.Campaign = &CampaignRun{Key: in.RequestID, Team: team.ID, Track: b.Track, Difficulty: b.Difficulty, Level: d.Level(s.BP), Start: t.now}
		out.Battle = s.Campaign
		out.Message = team.Title
		return nil
	}
	run := s.Campaign
	if run == nil || run.Key != in.Key || run.Track != b.Track || b.Team != run.Team || b.Difficulty != run.Difficulty {
		return errCampaignResult
	}
	team := d.Team(run.Team)
	if team == nil || !team.Active(t.now) || !team.Active(run.Start) {
		return errSeasonClosed
	}
	if len(b.Times) != 7 || b.Laps != course.Laps || b.Elapsed < course.Minimum || b.Elapsed > 1800000 || t.now-run.Start < b.Elapsed || t.now-run.Start > 2*60*60*1000 {
		return errCampaignResult
	}
	// As in team item races, the first racer to reach the line wins it for
	// their whole team. Finishing behind a rival still counts as a finish.
	rank, first, best := 1, 7, b.Elapsed
	for i, ms := range b.Times {
		if ms == 0 {
			continue
		}
		if ms < course.Minimum || ms > b.Elapsed {
			return errCampaignResult
		}
		if ms < best {
			best, first = ms, i
		}
		if ms < b.Elapsed {
			rank++
		}
	}
	won := first >= 4
	delta := d.Points[rank-1]
	before := s.BP
	s.BP = min(d.Thresholds[len(d.Thresholds)-1], max(0, before+delta))
	s.Campaign = nil
	verdict := "完赛"
	if won {
		verdict = "我方获胜"
		s.Progress["campaign.won"]++
	}
	s.Progress["campaign.finished"]++
	out.Message = fmt.Sprintf("%s · %s · 第 %d 名 · 战斗积分 %+d（%d）", team.Title, verdict, rank, s.BP-before, s.BP)
	out.Score = s.BP
	// The difficulty captions specify +30% and +50%. Use the normal team
	// race payout and the very same per-day cap as multiplayer settlements.
	rate := []float64{1, 1.30, 1.50}[run.Difficulty]
	winning := 2
	if won {
		winning = 1
	}
	reward := rewards.RaceRewards(rewards.RaceInput{Counted: 8, Mode: rewards.ModeTeam, WinningTeam: winning,
		Racers: []rewards.Racer{{PlayerID: t.id, Rank: rank, Finished: true, Team: 1}}, Rates: rewards.Rates{Exp: rate, Lucci: rate}})[0]
	day := rewards.BeijingDay(time.UnixMilli(t.now))
	counter, err := l.lockDaily(day, DailyRace)
	if err != nil {
		return err
	}
	exp := rewards.CapDaily(counter.exp, reward.Exp, rewards.DailyRaceExpCap)
	lucci := rewards.CapDaily(counter.lucci, reward.Lucci, rewards.DailyRaceLucciCap)
	applied, _, err := l.addExp(exp, "campaign", run.Key, team.Title)
	if err != nil {
		return err
	}
	if _, err = l.add(economy.Lucci, lucci, "campaign", run.Key, team.Title); err != nil {
		return err
	}
	if err = l.addDaily(day, DailyRace, exp, lucci); err != nil {
		return err
	}
	out.Message += fmt.Sprintf(" · 经验 +%d 金币 +%d", applied, lucci)
	signal := season.Signal{Kind: "campaign", Campaign: run.Team, Difficulty: run.Difficulty, Track: run.Track, Finished: true, Rank: rank, Won: won}
	var active []season.Task
	for _, task := range season.Data.Tasks {
		if task.Active(t.now) && task.Gain(signal) > 0 {
			active = append(active, task)
		}
	}
	return t.advance(signal, active, false)
}

package store_test

import (
	"context"
	"kartsim/internal/data/datatest"
	"kartsim/internal/data/season"
	"kartsim/internal/data/store"
	"testing"
	"time"
)

func TestCampaignTeamSettlement(t *testing.T) {
	db := datatest.MySQL(t)
	s := newGrantlessStore(db)
	ids, _ := messengerAccounts(t, db, 2)
	ctx := context.Background()
	d := season.Data.Campaign
	id := ids[0]
	n := 0
	now := d.From - 1
	input := &store.CampaignInput{Team: d.ID, Track: d.Courses[0].ID}
	action := func(kind, key, code string) store.SeasonResult {
		t.Helper()
		n++
		req := store.SeasonAction{Action: kind, RequestID: seasonID(n), Key: key, Battle: input}
		result, err := s.SeasonAction(ctx, id, now, req)
		if code != "" {
			expectCode(t, err, code)
			return result
		}
		if err != nil {
			t.Fatalf("%s #%d: %v", kind, n, err)
		}
		if again, err := s.SeasonAction(ctx, id, now, req); err != nil || again.Message != result.Message {
			t.Fatal(again, err)
		}
		return result
	}
	action("campaignStart", "", "SEASON_CLOSED")
	now++
	input.Difficulty = 3
	action("campaignStart", "", "INVALID_SEASON_ACTION")
	previous := int64(store.DefaultStartingLucci)
	var normal int64
	for i, diff := range []int{0, 1, 2, 1, 2} {
		input.Difficulty = diff
		r := action("campaignStart", "", "")
		key := r.Battle.Key
		input.Laps = d.Courses[0].Laps
		input.Elapsed = 165000
		input.Times = []int64{145000, 0, 0, 0, 140000, 0, 0}
		action("campaignEnd", key, "INVALID_CAMPAIGN_RESULT")
		now += int64(200 * time.Second / time.Millisecond)
		input.Difficulty++
		action("campaignEnd", key, "INVALID_CAMPAIGN_RESULT")
		input.Difficulty--
		input.Times[6] = 166000
		action("campaignEnd", key, "INVALID_CAMPAIGN_RESULT")
		input.Times[6] = 0
		if i == 0 {
			input.Times[4] = 0
		}
		result := action("campaignEnd", key, "")
		delta := result.Wallet.Lucci - previous
		if delta <= 0 || i == 2 && delta <= normal {
			t.Fatal("campaign payouts", delta, normal)
		}
		previous = result.Wallet.Lucci
		if i == 1 {
			normal = delta
		}
		action("campaignEnd", key, "INVALID_CAMPAIGN_RESULT")
		view, err := s.SeasonView(ctx, id, now)
		if err != nil || view.Tasks[2195] != min(int64(i), 3) || view.State.Progress["campaign.won"] != int64(i) || view.State.BP != i+5 || view.State.Campaign != nil {
			t.Fatal(view, err)
		}
	}
	rewards, err := s.RewardBox(ctx, id, now)
	if err != nil || len(rewards) != 2 {
		t.Fatal(rewards, err)
	}
	now = d.Until
	action("campaignStart", "", "SEASON_CLOSED")
	input.Team = 1
	action("campaignStart", "", "")
}

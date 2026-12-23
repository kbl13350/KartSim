package store

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"

	"kartsim/internal/data/lottery"
	"kartsim/internal/data/season"
)

func seasonCommand(in SeasonAction) string {
	data, _ := json.Marshal(in)
	return fmt.Sprintf("%x", sha256.Sum256(data))
}

type PixelRound struct {
	Key   string `json:"key"`
	Seed  uint32 `json:"seed"`
	Level int    `json:"level"`
	Start int64  `json:"start"`
	End   int64  `json:"end"`
}
type PixelMove struct {
	At     int `json:"at"`
	Column int `json:"column"`
}

const pixelDuration = 60000

// Use integer positions for both implementations. Each conveyor has its own
// direction and spacing. The claw reaches the nearer rows first, so a missed
// box on the front row can still lead to a hit on one of the other two.
func pixelConveyor(round PixelRound, lane, at int) (first, offset int) {
	speed := 105 + round.Level*25 + lane*18
	distance := at*speed/1000 + int(round.Seed>>(lane*8)&255)
	return distance / 235, distance % 235
}

func PixelScore(round PixelRound, moves []PixelMove) (int, error) {
	if round.Level < 1 || round.Level > 3 || len(moves) > 50 {
		return 0, errSeasonAction
	}
	prev, position, score := -1200, 4, 0
	taken := map[int]bool{}
	for _, m := range moves {
		if m.At < 0 || m.At >= pixelDuration || m.Column < 0 || m.Column > 8 || m.At-prev < 1200 {
			return 0, errSeasonAction
		}
		distance := max(m.Column-position, position-m.Column)
		if m.At-max(0, prev+1000) < distance*100 {
			return 0, errSeasonAction
		}
		prev, position = m.At, m.Column
		for lane, delay := range []int{380, 530, 675} {
			if m.At+delay > pixelDuration {
				break
			}
			first, off := pixelConveyor(round, lane, m.At+delay)
			caught := false
			for i := 0; i < 6; i++ {
				id := (first+i)*3 + lane
				if taken[id] {
					continue
				}
				x := i*235 - off
				if lane == 1 {
					x = 960 - x
				}
				if d := x - m.Column*120; d < -48 || d > 48 {
					continue
				}
				n := (round.Seed^uint32(id+1)*2246822519)*1664525 + 1013904223
				tier := int(n>>16) % 5
				score += []int{-100, 100, 200, 300, 600}[tier] * (round.Level + 1) / 2
				taken[id] = true
				caught = true
				break
			}
			if caught {
				break
			}
		}
	}
	return max(0, score), nil
}
func (t *seasonTx) pixel(in SeasonAction, inv *lotteryTx, result *SeasonResult) error {
	cfg := season.Data.Pixel
	s := &t.state
	if in.Action == "pixelStart" {
		if !cfg.Active(t.now) {
			return errSeasonClosed
		}
		if in.Index < 1 || in.Index > 3 {
			return errSeasonAction
		}
		if s.Pixel != nil && t.now < s.Pixel.End+90000 {
			return errSeasonLocked
		}
		if ok, err := inv.consume(lottery.ItemKey{Category: cfg.Cost.Category, ItemID: cfg.Cost.ItemID}, cfg.Cost.Count); err != nil {
			return err
		} else if !ok {
			return errNotEnoughItems
		}
		var b [20]byte
		if _, err := rand.Read(b[:]); err != nil {
			return err
		}
		start := t.now + 3000
		s.Pixel = &PixelRound{Key: hex.EncodeToString(b[:16]), Seed: binary.BigEndian.Uint32(b[16:]), Level: in.Index, Start: start, End: start + pixelDuration}
		result.Round = s.Pixel
		result.Message = "像素娃娃机"
		return nil
	}
	if s.Pixel == nil || s.Pixel.Key != in.Key || t.now < s.Pixel.End || t.now > s.Pixel.End+90000 {
		return errSeasonLocked
	}
	score, err := PixelScore(*s.Pixel, in.Moves)
	if err != nil {
		return err
	}
	for _, stage := range cfg.Stages {
		if score >= stage.Points {
			result.Stocks = stage.Stocks
		}
	}
	result.Score = score
	result.Message = fmt.Sprintf("像素娃娃机 %d 分", score)
	s.Progress["pixelBest"] = max(s.Progress["pixelBest"], int64(score))
	s.Pixel = nil
	return nil
}

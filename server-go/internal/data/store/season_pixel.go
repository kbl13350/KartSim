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

const pixelDuration = 45000

// PixelScore replays the release-style crane input, never accepting a total
// from the client. Nine columns, four freshly randomized gifts per wave.
// All distances, cooldowns and wave boundaries use integer milliseconds.
func PixelScore(round PixelRound, moves []PixelMove) (int, error) {
	if round.Level < 1 || round.Level > 3 {
		return 0, errSeasonAction
	}
	prev, position, score := -1000, 4, 0
	taken := map[int]bool{}
	for _, m := range moves {
		if m.At < 0 || m.At >= pixelDuration || m.Column < 0 || m.Column >= 9 || m.At-prev < 950 {
			return 0, errSeasonAction
		}
		distance := max(m.Column-position, position-m.Column)
		if m.At-max(0, prev+600) < distance*100 {
			return 0, errSeasonAction
		}
		prev, position = m.At, m.Column
		wave := (m.At + 400) / (3100 - round.Level*500)
		for index := 0; index < 4; index++ {
			id := wave*4 + index
			if taken[id] {
				continue
			}
			n := round.Seed + uint32(wave)*2654435761
			column := (int(n%9) + index*2) % 9
			if column != m.Column {
				continue
			}
			n = (n^uint32(index+1)*2246822519)*1664525 + 1013904223
			tier := int(n>>16) % 5
			score += []int{0, 80, 120, 180, 250}[tier] * (round.Level + 1) / 2
			taken[id] = true
			break
		}
	}
	return score, nil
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

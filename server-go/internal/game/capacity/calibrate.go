package capacity

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"slices"
	"time"
)

// Estimate separates a resource projection from the load that auto may admit.
// Next is an experiment for the operator, never a setting.
type Estimate struct {
	Plan                                 Plan
	Samples, Observed, Mixed, Full, Next int
}

type sample struct {
	Time                            int64
	Host, Node                      string
	CPUs, PID, Players, Rooms       int
	CPU, Busy, Hottest, RSS, TxMbps float64
	// Require explicit healthy readings. Missing telemetry is not success.
	Drops, UDPErrors, Pending *int
	WriteFail, WebRTC         *bool
}

func percentile[T int | float64](v []T, pct int) T {
	slices.Sort(v)
	return v[(len(v)*pct+99)/100-1]
}

// Calibrate reads one uninterrupted run of scripts/sample-capacity.py.
// A failed calibration never partly changes a plan. Callers retain Suggest.
func Calibrate(r io.Reader, h Hardware, in Inputs, node string, now time.Time) (Estimate, error) {
	if h.OS != "linux" || h.Hostname == "" || node == "" || h.UsableCPUs != h.LogicalCPUs || h.UsableCPUs <= 0 || h.MemoryMB() <= 0 {
		return Estimate{}, errors.New("需要独占 Linux 主机、完整 CPU 配额及已知内存")
	}
	p := Suggest(h, in)
	var players []int
	var mixed, full []float64
	rss, tx, fullTx := MemoryPerPlayerMB, UplinkPerPlayerMbps, UplinkPerPlayerMbps
	var prev sample
	backlog := 0
	scanner := bufio.NewScanner(r)
	scanner.Buffer(make([]byte, 4096), 4096)
	for scanner.Scan() {
		i := len(players) + 1
		var s sample
		if i > 720 || json.Unmarshal(scanner.Bytes(), &s) != nil || s.Host != h.Hostname || s.Node != node || s.CPUs != h.LogicalCPUs || s.PID <= 0 ||
			s.Time < now.Add(-24*time.Hour).Unix() || s.Time > now.Unix()+30 ||
			(i > 1 && (s.PID != prev.PID || s.Time-prev.Time < 4 || s.Time-prev.Time > 7)) {
			return Estimate{}, fmt.Errorf("第 %d 条样本格式、来源、时效或连续性不符", i)
		}
		if s.Players < max(MinPlayers, p.MaxPlayers*8/10) || s.Players > MaxPlayers || s.Rooms <= 0 || s.Rooms > MaxPlayers ||
			s.CPU <= 0 || s.CPU > 101 || s.Busy <= 0 || s.Busy > 100 || s.Hottest <= 0 || s.Hottest > 100 ||
			s.RSS <= 0 || s.RSS > float64(h.MemoryMB()) || s.TxMbps <= 0 {
			return Estimate{}, fmt.Errorf("第 %d 条负载不足或指标无效", i)
		}
		if s.Drops == nil || *s.Drops != 0 || s.UDPErrors == nil || *s.UDPErrors != 0 || s.Pending == nil || *s.Pending < 0 ||
			s.WriteFail == nil || *s.WriteFail || s.WebRTC == nil || !*s.WebRTC {
			return Estimate{}, fmt.Errorf("第 %d 条网络或结算异常，或缺少健康指标", i)
		}
		if *s.Pending > 0 {
			backlog++
		} else {
			backlog = 0
		}
		if backlog >= 6 || *s.Pending > 8 {
			return Estimate{}, errors.New("结算队列持续未清空或积压超过 8 条")
		}
		n := float64(s.Players)
		// Compute a joint cost per player. 1.0 exhausts the budget of
		// 60% machine CPU or 75% of the busiest logical CPU.
		cost := max(max(s.CPU, s.Busy)/60, s.Hottest/75) / n
		// In a replay, three racers cost ~57% of a full room per racer.
		// Model a fixed cost plus one copy per opponent. The room mean
		// underestimates the player-weighted mean, so errs on the safe side.
		factor := 0.4 + 0.6*min(max(n/float64(s.Rooms)-1, 0), 7)/7
		mixed = append(mixed, cost)
		full = append(full, cost/factor)
		players = append(players, s.Players)
		rss = max(rss, s.RSS/n)
		tx = max(tx, s.TxMbps/n)
		fullTx = max(fullTx, s.TxMbps/n/factor)
		prev = s
	}
	if err := scanner.Err(); err != nil {
		return Estimate{}, err
	}
	if len(players) < 60 {
		return Estimate{}, errors.New("连续高负载样本不足 60 条")
	}
	// Keep any operator-specified CPU ceiling. Charge base memory even if
	// already included in RSS, and never reduce the default per-user costs.
	cpu := func(costs []float64) int {
		limit := int(min(MaxPlayers, math.Floor(1/percentile(costs, 95))))
		if in.PlayersPerCore > 0 {
			limit = min(limit, p.CPUPlayers)
		}
		return limit
	}
	p.MemoryPlayers = max(0, int(float64(p.MemoryLimitMB-BaseMemoryMB)/rss))
	mixedLimit := min(cpu(mixed), p.MemoryPlayers)
	if in.UplinkMbps > 0 {
		mixedLimit = min(mixedLimit, int(in.UplinkMbps*UplinkUse/tx))
		p.UplinkPlayers = int(in.UplinkMbps * UplinkUse / fullTx)
	}
	e := Estimate{Samples: len(players), Observed: percentile(players, 90), Mixed: mixedLimit}
	p.CPUPlayers = cpu(full)
	e.Full = min(p.CPUPlayers, p.MemoryPlayers)
	if in.UplinkMbps > 0 {
		e.Full = min(e.Full, p.UplinkPlayers)
	}
	if e.Full < MinPlayers {
		return Estimate{}, errors.New("资源预算不足以容纳一间满房")
	}
	// No known uplink means no automatic increase over the static plan.
	p.MaxPlayers, p.LimitedBy = e.Observed, "实测人数 P90"
	if in.UplinkMbps == 0 {
		if base := Suggest(h, in).MaxPlayers; base < p.MaxPlayers {
			p.MaxPlayers, p.LimitedBy = base, "带宽未知，沿用静态上限"
		}
	} else if next := min(e.Full, e.Observed*11/10) / MinPlayers * MinPlayers; next > e.Observed {
		e.Next = next
	}
	if p.CPUPlayers < p.MaxPlayers {
		p.MaxPlayers, p.LimitedBy = p.CPUPlayers, "cpu"
	}
	if p.MemoryPlayers < p.MaxPlayers {
		p.MaxPlayers, p.LimitedBy = p.MemoryPlayers, "memory"
	}
	if in.UplinkMbps > 0 && p.UplinkPlayers < p.MaxPlayers {
		p.MaxPlayers, p.LimitedBy = p.UplinkPlayers, "uplink"
	}
	p.Derive()
	e.Plan = p
	return e, nil
}

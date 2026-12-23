package lobby

import (
	"cmp"
	_ "embed"
	"encoding/binary"
	"encoding/json"
	"math"
	"slices"
	"time"

	"kartsim/internal/game/itemmode"
	"kartsim/internal/shared/competition"
	"kartsim/internal/shared/rewards"
)

// The client supplies the arenas, poses and item timings. The round clock,
// catch radius, overtime limit and dropped-flag timeout are server rules.
const (
	flagLimit     = 180_000
	flagOvertime  = 60_000
	flagAbandoned = 12_000
	flagCatch     = 5.5
	flagPortal    = 10.0
	flagFresh     = 2000
)

type flagPoint = deathmatchVector
type flagPose struct {
	Position flagPoint `json:"position"`
	Forward  flagPoint `json:"forward"`
}
type flagArena struct {
	ID             string
	Cubes          int
	Center         flagPoint
	Neutral, Goals []flagPoint
	Single, Team   []flagPose
}

//go:embed flag-arenas.json
var flagMaps []byte
var arenas = func() map[string]*flagArena {
	var maps []flagArena
	if err := json.Unmarshal(flagMaps, &maps); err != nil {
		panic(err)
	}
	result := map[string]*flagArena{}
	for i := range maps {
		a := &maps[i]
		if len(a.Single) != 8 || len(a.Team) != 8 || len(a.Goals) != 2 || a.Cubes < 1 {
			panic("incomplete flag arena")
		}
		result[a.ID] = a
	}
	for _, id := range competition.RotationSchedule.Tracks {
		if result[id] == nil {
			panic("missing arena: " + id)
		}
	}
	return result
}()

type flagPlayer struct {
	Held     int64 `json:"heldMs"`
	Captures int   `json:"captures"`
	Steals   int   `json:"steals"`
	last     flagPoint
	seq      uint32
	at       int64
	seen     bool
	blocked  int64
}
type flagRace struct {
	Rules    string                 `json:"ruleset"`
	Type     int                    `json:"gameType"`
	Starts   []flagPose             `json:"spawns"`
	Goals    []flagPoint            `json:"goals"`
	Center   flagPoint              `json:"center"`
	Position flagPoint              `json:"position"`
	Players  map[string]*flagPlayer `json:"players"`
	Holder   string                 `json:"holder"`
	Since    int64                  `json:"since"`
	ReadyAt  int64                  `json:"readyAt"`
	DropAt   int64                  `json:"dropAt"`
	Scores   [2]int                 `json:"scores"`
	Overtime bool                   `json:"overtime"`
	Outcome  string                 `json:"outcome,omitempty"`
	Seq      int                    `json:"sequence"`
}

func freezeFlag(rc *race) {
	a := arenas[rc.trackID]
	m := competition.Special(rc.gameplay)
	f := &flagRace{Rules: "web-flag-v1", Type: m.GameType, Starts: a.Single, Goals: a.Goals, Center: a.Center, Position: a.Center, Players: map[string]*flagPlayer{}}
	if m.Team {
		f.Starts = a.Team
	}
	for _, id := range rc.rosterIDs {
		f.Players[id] = &flagPlayer{}
	}
	rc.flag = f
}

func (f *flagRace) release(now int64, reset bool) {
	if p := f.Players[f.Holder]; p != nil {
		p.Held += max(int64(0), now-f.Since)
		f.Position = p.last
		p.blocked = now + competition.RotationSchedule.Drop
	}
	f.Holder = ""
	f.Since = 0
	f.DropAt = now
	f.ReadyAt = now
	if reset {
		f.Position = f.Center
		f.DropAt = 0
		f.ReadyAt = now + competition.RotationSchedule.Reset
	}
	f.Seq++
}
func (f *flagRace) take(id string, now int64) {
	f.Holder = id
	f.Since = now
	f.DropAt = 0
	f.ReadyAt = now
	f.Seq++
}
func flagTeamsRemain(r *room) bool {
	ids := racers(r)
	return len(ids) >= 2 && (r.mode != "team" || !deathmatchTeamGone(r))
}
func (l *Lobby) startFlagClock(r *room) {
	rc := r.race
	deadline := *rc.startAt + flagLimit
	rc.finishDeadline = &deadline
	l.scheduleFlag(r.id, rc.id, deadline)
}
func (l *Lobby) scheduleFlag(roomID, raceID string, deadline int64) {
	l.schedule(time.Duration(max(int64(1), min(int64(500), deadline-l.clock.Now())))*time.Millisecond, func() {
		r := l.rooms[roomID]
		if r == nil || r.race == nil || r.race.id != raceID || r.race.flag == nil || r.phase != "countdown" && r.phase != "racing" {
			return
		}
		rc := r.race
		f, now := rc.flag, l.clock.Now()
		changed := false
		if now >= deadline {
			if r.mode == "team" && !f.Overtime && f.Scores[0] == f.Scores[1] {
				f.Overtime = true
				f.Seq++
				deadline += flagOvertime
				rc.finishDeadline = &deadline
				changed = true
			} else {
				l.finishFlag(r, "timeout", deadline)
				return
			}
		}
		if p := f.Players[f.Holder]; p != nil && now-p.at >= flagFresh {
			f.release(p.at+flagFresh, false)
			changed = true
		}
		if f.DropAt > 0 && now >= f.DropAt+flagAbandoned {
			f.release(now, true)
			changed = true
		}
		if changed {
			r.revision++
			l.broadcastRoom(r, nil)
		}
		l.scheduleFlag(roomID, raceID, deadline)
	})
}

// Observe the validated driving stream, including frames whose peers use
// direct transport. A reset may return a rider to its own spawn but cannot
// carry a flag across the arena. Reject stale motion and excessive steps.
func (l *Lobby) observeFlag(r *room, id string, frame []byte) {
	rc, now := r.race, l.clock.Now()
	f := rc.flag
	if r.phase != "racing" || now >= *rc.finishDeadline || frame[0] < 2 {
		return
	}
	p := f.Players[id]
	if p == nil {
		return
	}
	seq := binary.LittleEndian.Uint32(frame[4:])
	if p.seen && int32(seq-p.seq) <= 0 {
		return
	}
	b := frame[motionHeaderLength:]
	v := flagPoint{X: float64(f32(b, 4)), Y: float64(f32(b, 12)), Z: -float64(f32(b, 8))}
	slot := rc.startSlots[slices.Index(rc.rosterIDs, id)]
	spawn := f.Starts[slot].Position
	last, at := p.last, p.at
	if !p.seen {
		last, at = spawn, *rc.startAt
	}
	distance := deathmatchDistance(v, last)
	moved := false
	if math.IsNaN(distance) || math.IsInf(distance, 0) {
		return
	}
	if distance > 5+float64(now-at)*0.16 || p.seen && now-at >= flagFresh {
		if f.Holder == id {
			f.release(now, true)
			moved = true
		}
		if deathmatchDistance(v, spawn) > 12 {
			// Re-anchor on a reset to the course, without granting a pickup.
			p.blocked = now + competition.RotationSchedule.Drop
		}
		distance = 0
	}
	p.last, p.at, p.seq, p.seen = v, now, seq, true
	rc.progress[id] = min(float64(now-*rc.startAt)*0.14, rc.progress[id]+distance)
	if f.Holder == "" && now >= p.blocked && now >= f.ReadyAt && deathmatchDistance(f.Position, v) <= flagCatch {
		f.take(id, now)
		moved = true
	} else if f.Holder == id && r.mode == "team" {
		team := rc.rosterTeams[id]
		if deathmatchDistance(v, f.Goals[team-1]) <= flagPortal {
			p.Captures++
			f.Scores[team-1]++
			f.release(now, true)
			if f.Overtime {
				l.finishFlag(r, "golden", now)
				return
			}
			moved = true
		}
	}
	if moved {
		r.revision++
		l.broadcastRoom(r, nil)
	}
}

func (l *Lobby) flagHit(r *room, h itemmode.Hit, now int64) {
	rc := r.race
	f := rc.flag
	if f == nil || r.phase != "racing" || now >= *rc.finishDeadline || h.Result != itemmode.ResultHit || h.VictimID != f.Holder || f.Holder == "" {
		return
	}
	if h.UserID != "" && (h.UserID == h.VictimID || r.mode == "team" && rc.rosterTeams[h.UserID] == rc.rosterTeams[h.VictimID]) {
		return
	}
	f.release(now, false)
	if p := f.Players[h.UserID]; p != nil && !rc.isOut(h.UserID) {
		p.Steals++
		if r.mode == "individual" && p.seen && now-p.at < flagFresh && now >= p.blocked {
			f.take(h.UserID, now)
		}
	}
	r.revision++
	l.broadcastRoom(r, nil)
}

func (l *Lobby) finishFlag(r *room, reason string, at int64) {
	rc := r.race
	if r.phase != "racing" || rc.resultsSet {
		return
	}
	f := rc.flag
	ended := max(*rc.startAt, min(at, *rc.finishDeadline))
	f.release(ended, false)
	f.Outcome = reason
	if r.mode == "team" {
		rc.teamScores = &f.Scores
		if f.Scores[0] > f.Scores[1] {
			rc.winningTeam = 1
		} else if f.Scores[1] > f.Scores[0] {
			rc.winningTeam = 2
		}
		if reason == "left" {
			rc.winningTeam = 0
			for _, id := range racers(r) {
				rc.winningTeam = rc.rosterTeams[id]
			}
		}
	}
	rc.finishDeadline = &ended
	over := ended + 6000
	rc.raceOverAt = &over
	order := slices.Clone(rc.loadedIDs)
	slices.SortStableFunc(order, func(a, b string) int {
		x, y := f.Players[a], f.Players[b]
		return cmp.Or(compareBool(rc.isOut(a), rc.isOut(b)), compareBool(rc.rosterTeams[a] != rc.winningTeam, rc.rosterTeams[b] != rc.winningTeam),
			cmp.Compare(y.Captures, x.Captures), cmp.Compare(y.Held, x.Held), cmp.Compare(y.Steals, x.Steals))
	})
	elapsed := int(ended - *rc.startAt)
	counted, in := firstSeatOfAccount(rc), rewards.RaceInput{}
	for i, id := range order {
		row := resultRow{playerID: id, rank: i + 1, titles: []string{}}
		done := !rc.isOut(id) && int64(elapsed) >= minRewardedRaceMs
		if done {
			row.elapsedMs = &elapsed
			row.points = finishPoints[i]
		}
		rc.results = append(rc.results, row)
		if counted(id) {
			in.Racers = append(in.Racers, rewards.Racer{PlayerID: id, Team: rc.rosterTeams[id], Rank: i + 1, Finished: done})
		}
	}
	rc.resultsSet = true
	if reason == "left" && int64(elapsed) < minRewardedRaceMs {
		cancelBraveRace(r, "MEMBER_LEFT")
		r.revision++
		l.broadcastRoom(r, nil)
		return
	}
	l.setRewards(r, in, rc.outIDs)
	r.phase = "finished"
	r.revision++
	l.saveResults(r)
	l.broadcastRoom(r, nil)
}

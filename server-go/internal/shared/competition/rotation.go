package competition

import (
	_ "embed"
	"encoding/json"
	"slices"
	"time"
)

const (
	RotationChannel = "RotationMode"
	FlagTeam        = "flagTeam"
	FlagIndividual  = "flagIndi"
	DuoSpeed        = "speedDuo"
	DuoItem         = "itemDuo"
	MiniGround      = "miniGround"
	MiniBoost       = "miniBoost"
)

type RotationTask struct {
	Type, Limit, Rank, Stock, RP, Lucci int
}
type RotationMode struct {
	ID, GameType, Subtype   int
	Channel, Gameplay, Name string
	Days                    []int
	Tasks                   []RotationTask
	Team, Item              bool
	From, Until             int64
}

//go:embed rotation.json
var rotationData []byte
var RotationSchedule struct {
	Modes       []RotationMode
	DuoPoints   [9]int
	Tracks      []string
	Drop, Reset int64
}

func init() {
	if err := json.Unmarshal(rotationData, &RotationSchedule); err != nil {
		panic(err)
	}
	for i, m := range RotationSchedule.Modes {
		if m.Name == "" || m.ID <= 0 || Special(m.Gameplay) != &RotationSchedule.Modes[i] ||
			(m.Channel == RotationChannel && (len(m.Days) == 0 || len(m.Tasks) != 2)) {
			panic("invalid rotation entry")
		}
	}
}
func Special(gameplay string) *RotationMode {
	for i := range RotationSchedule.Modes {
		m := &RotationSchedule.Modes[i]
		if m.Gameplay == gameplay {
			return m
		}
	}
	return nil
}
func (m *RotationMode) Open(now int64) bool {
	if m == nil || now < m.From || m.Until != 0 && now >= m.Until {
		return false
	}
	return len(m.Days) == 0 || slices.Contains(m.Days, int(time.UnixMilli(now).In(tierZone).Weekday()))
}
func IsFlag(g string) bool        { return g == FlagTeam || g == FlagIndividual }
func IsDuo(g string) bool         { return g == DuoSpeed || g == DuoItem }
func IsRotation(g string) bool    { m := Special(g); return m != nil && m.Channel == RotationChannel }
func IsSpecialItem(g string) bool { m := Special(g); return m != nil && m.Item }
func Teams(g string) int {
	if IsDuo(g) {
		return 4
	}
	return 2
}

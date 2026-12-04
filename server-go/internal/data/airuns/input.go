// Package airuns validates uploaded driving inputs and generated replays.
// Results are browser simulations, not server-verified race records.
package airuns

import (
	"encoding/json"
	"errors"
	"regexp"
	"strings"
	"unicode/utf8"
)

const MaxFileBytes = 8 << 20
const MaxDurationMs = 600000
const TickMs = 16

var ErrInput = errors.New("invalid AI input recording")
var trackID = regexp.MustCompile(`^[A-Za-z0-9_]{1,64}$`)

// Check resource identity, not just a display title: some cardboard karts are
// labelled "神秘车辆". KSV v12 equipment uses signed 16-bit IDs.
func KartAllowed(id int, internalID, title string) bool {
	return id > 0 && id <= 65535 && !strings.Contains(strings.ToLower(internalID), "dummybox") &&
		!strings.Contains(title, "纸箱") && !strings.Contains(title, "紙箱")
}

type Config struct {
	TrackID    string `json:"trackId"`
	KartID     int    `json:"kartId"`
	Laps       int    `json:"laps"`
	Speed      int    `json:"speed"`
	Booster    int    `json:"booster"`
	StartSlot  int    `json:"startSlot"`
	DurationMs int    `json:"durationMs"`
}

// Parse ignores supplied physics, positions, display names and claimed results.
func Parse(raw []byte) (Config, error) {
	var file struct {
		Format string `json:"format"`
		Timing struct {
			TickMs int `json:"tickMs"`
		} `json:"timing"`
		Conversion struct {
			Configuration struct {
				Track           string `json:"track"`
				Kart            *int   `json:"kart"`
				Speed           *int   `json:"speed"`
				Region          string `json:"region"`
				ResourceVersion string `json:"resourceVersion"`
				PersonalNitro   *bool  `json:"personalNitro"`
				StartSlot       *int   `json:"startSlot"`
			} `json:"sourceConfiguration"`
		} `json:"conversion"`
		Race struct {
			TrackID string `json:"trackId"`
			Kart    struct {
				ItemID *int `json:"itemId"`
			} `json:"kart"`
			Laps int `json:"laps"`
		} `json:"race"`
		Ticks []struct {
			Tick   *int `json:"tick"`
			TimeMs *int `json:"timeMs"`
			Edges  *[]struct {
				Action *int  `json:"action"`
				Down   *bool `json:"down"`
			} `json:"edges"`
		} `json:"ticks"`
	}
	if len(raw) == 0 || len(raw) > MaxFileBytes || !utf8.Valid(raw) || json.Unmarshal(raw, &file) != nil {
		return Config{}, ErrInput
	}
	c := file.Conversion.Configuration
	if file.Format != "kart-ai-live-trajectory-v1" || file.Timing.TickMs != TickMs ||
		!trackID.MatchString(file.Race.TrackID) || !strings.EqualFold(file.Race.TrackID, c.Track) ||
		c.Kart == nil || file.Race.Kart.ItemID == nil || *c.Kart != *file.Race.Kart.ItemID || *c.Kart < 0 || *c.Kart > 65535 ||
		c.Speed == nil || *c.Speed < 0 || *c.Speed > 9 || c.PersonalNitro == nil ||
		c.StartSlot == nil || *c.StartSlot < 0 || *c.StartSlot > 8 ||
		c.Region != "国服" || c.ResourceVersion != "p3553" ||
		file.Race.Laps < 1 || file.Race.Laps > 9 || len(file.Ticks) < 1 || len(file.Ticks)*TickMs > MaxDurationMs {
		return Config{}, ErrInput
	}
	for i, tick := range file.Ticks {
		if tick.Tick == nil || *tick.Tick != i || tick.TimeMs == nil || *tick.TimeMs != i*TickMs || tick.Edges == nil || len(*tick.Edges) > 64 {
			return Config{}, ErrInput
		}
		for _, edge := range *tick.Edges {
			if edge.Action == nil || edge.Down == nil {
				return Config{}, ErrInput
			}
			switch *edge.Action {
			case 0, 1, 2, 3, 4, 5, 6, 8, 11:
			default:
				return Config{}, ErrInput
			}
		}
	}
	booster := 0
	if !*c.PersonalNitro {
		booster = 1
	}
	return Config{file.Race.TrackID, *c.Kart, file.Race.Laps, *c.Speed, booster, *c.StartSlot, len(file.Ticks) * TickMs}, nil
}

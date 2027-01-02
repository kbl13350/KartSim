// Package airuns validates uploaded driving inputs and generated replays.
// Results are browser simulations, not server-verified race records.
package airuns

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"unicode/utf8"
)

const MaxFileBytes = 8 << 20
const MaxDurationMs = 600000

// TickMs is the tick length of a recording that names 16 ms, as every
// recording did before one could name 8.
const TickMs = 16

// MinTickMs is the shortest tick length a recording may be written in. Every
// run's length is a multiple of it.
const MinTickMs = 8

// ValidTick reports whether a recording may be written in ticks of ms
// milliseconds (FINGERING_STANDARD.md, 帧长). The browser runs a recording at
// its own tick length; the same keys in another tick length drive differently.
func ValidTick(ms int) bool {
	return ms == TickMs || ms == MinTickMs
}

var ErrInput = errors.New("invalid AI input recording")
var trackID = regexp.MustCompile(`^[A-Za-z0-9_]{1,64}$`)

// Check resource identity, not just a display title: some cardboard karts are
// labelled "神秘车辆". KSV v12 equipment uses signed 16-bit IDs.
func KartAllowed(id int, internalID, title string) bool {
	if id < 0 || id > 65535 || (id == 0 && internalID != "practiceV1") {
		return false
	}
	return !strings.Contains(strings.ToLower(internalID), "dummybox") &&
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

// Keys digests the ordered key timeline, its tick length and its physics version.
// The latter two are implicit for legacy 16 ms recordings.
type Keys [sha256.Size]byte

// InputHash names what drives a run: the key timeline and the race it is run
// in (c as saved, after the player's selection). Two uploads with the same
// hash replay tick for tick the same, so the second adds nothing to the AI 榜.
// The file's name, spacing, recorded positions and claimed time are not in it;
// the run's length is, through the number of ticks in keys.
func InputHash(c Config, keys Keys) string {
	h := sha256.New()
	fmt.Fprintf(h, "kart-ai-input-v1\n%s\n%d %d %d %d %d\n", strings.ToLower(c.TrackID), c.KartID, c.Laps, c.Speed, c.Booster, c.StartSlot)
	h.Write(keys[:])
	return hex.EncodeToString(h.Sum(nil))
}

// Parse ignores supplied vehicle tuning, positions, display names and claimed results.
func Parse(raw []byte) (Config, error) {
	c, _, err := ParseKeys(raw)
	return c, err
}

// ParseKeys is Parse that also digests the key timeline, for InputHash.
func ParseKeys(raw []byte) (Config, Keys, error) {
	var file struct {
		Format         string          `json:"format"`
		PhysicsVersion json.RawMessage `json:"physicsVersion"`
		Timing         struct {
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
		return Config{}, Keys{}, ErrInput
	}
	c := file.Conversion.Configuration
	tickMs := file.Timing.TickMs
	if file.Format != "kart-ai-live-trajectory-v1" || !ValidTick(tickMs) ||
		!trackID.MatchString(file.Race.TrackID) || !strings.EqualFold(file.Race.TrackID, c.Track) ||
		c.Kart == nil || file.Race.Kart.ItemID == nil || *c.Kart != *file.Race.Kart.ItemID || *c.Kart < 0 || *c.Kart > 65535 ||
		c.Speed == nil || *c.Speed < 0 || *c.Speed > 9 || c.PersonalNitro == nil ||
		c.StartSlot == nil || *c.StartSlot < 0 || *c.StartSlot > 8 ||
		c.Region != "国服" || c.ResourceVersion != "p3553" ||
		file.Race.Laps < 1 || file.Race.Laps > 9 || len(file.Ticks) < 1 || len(file.Ticks)*tickMs > MaxDurationMs {
		return Config{}, Keys{}, ErrInput
	}
	// Missing means V1. In particular an explicit null is not a valid version.
	var version float64
	if file.PhysicsVersion != nil {
		if json.Unmarshal(file.PhysicsVersion, &version) != nil || (version != 1 && version != 2) {
			return Config{}, Keys{}, ErrInput
		}
	}
	digest := sha256.New()
	// Preserve both existing V1 hashes (including 8 ms) when backfilling old rows.
	if version == 2 {
		digest.Write([]byte("physicsVersion 2\n"))
	}
	// The same events in 8 ms ticks are another timeline than in 16 ms ticks.
	// A 16 ms file's digest is what it was before a file could name 8: it
	// starts with an edge count, at most 64, never with this text.
	if tickMs != TickMs {
		fmt.Fprintf(digest, "tickMs %d\n", tickMs)
	}
	line := make([]byte, 0, 65)
	for i, tick := range file.Ticks {
		if tick.Tick == nil || *tick.Tick != i || tick.TimeMs == nil || *tick.TimeMs != i*tickMs || tick.Edges == nil || len(*tick.Edges) > 64 {
			return Config{}, Keys{}, ErrInput
		}
		// One byte for the tick's edge count, then one per edge: the action, with the top bit for down.
		line = append(line[:0], byte(len(*tick.Edges)))
		for _, edge := range *tick.Edges {
			if edge.Action == nil || edge.Down == nil {
				return Config{}, Keys{}, ErrInput
			}
			switch *edge.Action {
			case 0, 1, 2, 3, 4, 5, 6, 8, 11:
			default:
				return Config{}, Keys{}, ErrInput
			}
			key := byte(*edge.Action)
			if *edge.Down {
				key |= 0x80
			}
			line = append(line, key)
		}
		digest.Write(line)
	}
	var keys Keys
	digest.Sum(keys[:0])
	booster := 0
	if !*c.PersonalNitro {
		booster = 1
	}
	return Config{file.Race.TrackID, *c.Kart, file.Race.Laps, *c.Speed, booster, *c.StartSlot, len(file.Ticks) * tickMs}, keys, nil
}

package rewards

import (
	"crypto/sha256"
	_ "embed"
	"encoding/binary"
	"encoding/json"
	"fmt"

	"kartsim/internal/shared/competition"
)

//go:embed bonuses.json
var bonusSource []byte

type bonusRule struct {
	Kind                                                                string
	MulRp1, MulLucci1, MulRpIndi, MulLucciIndi, MulRpTeam, MulLucciTeam int
	WinTeamRpMul, WinTeamLucciMul                                       int
	Exp, Lucci                                                          [2]int
}

var bonusTable struct{ Character, Pet, FlyingPet map[int]bonusRule }

func init() {
	if err := json.Unmarshal(bonusSource, &bonusTable); err != nil {
		panic(err)
	}
}

type EquipmentBonus struct{ Exp, Lucci int }

// Apply applies additive percentages to base experience and lucci. It never
// multiplies item pickups, event currency or the administrator's fixed grant.
func (b EquipmentBonus) Apply(r Reward) Reward {
	r.Exp = ApplyRate(r.Exp, float64(100+b.Exp)/100)
	r.Lucci = ApplyRate(r.Lucci, float64(100+b.Lucci)/100)
	return r
}

type bonusMember struct {
	PlayerID  string
	Team      int
	Equipment struct{ ItemIDs map[string]int }
}

type bonusResult struct {
	PlayerID  string
	Rank      int
	ElapsedMs *int
}

type bonusRace struct {
	RP          *competition.RPDraws
	Roster      []bonusMember
	Results     []bonusResult
	WinningTeam int
	TeamScores  map[string]int
	Gameplay    string
}

// RaceBonuses uses only the frozen, ownership-checked roster and authoritative
// results. Both the lobby display and settlement use the same draw per race,
// racer, slot and currency, even if the settlement is retried on a new node.
func RaceBonuses(raceID string, team bool, raw json.RawMessage, finishers map[string]bool) map[string]EquipmentBonus {
	var race bonusRace
	if json.Unmarshal(raw, &race) != nil || len(race.Roster) == 0 {
		return nil
	}
	seats := make(map[string]bonusMember)
	for _, m := range race.Roster {
		if _, ok := finishers[m.PlayerID]; ok {
			race.RP.Apply(m.PlayerID, m.Equipment.ItemIDs)
			seats[m.PlayerID] = m
		}
	}
	if team && race.Gameplay != "item" && len(race.TeamScores) == 2 && race.TeamScores["1"] == race.TeamScores["2"] {
		race.WinningTeam = 0
	}
	ranks := make(map[string]int)
	firstOpponent, lastWinner, finished := int(^uint(0)>>1), 0, 0
	for _, result := range race.Results {
		m, ok := seats[result.PlayerID]
		if !ok || result.Rank < 1 || result.ElapsedMs == nil || !finishers[result.PlayerID] {
			continue
		}
		ranks[result.PlayerID] = result.Rank
		finished++
		if m.Team == race.WinningTeam {
			lastWinner = max(lastWinner, result.Rank)
		} else {
			firstOpponent = min(firstOpponent, result.Rank)
		}
	}
	perfect := race.WinningTeam > 0 && lastWinner > 0 && lastWinner < firstOpponent
	for id, m := range seats {
		if m.Team == race.WinningTeam && ranks[id] == 0 {
			perfect = false
		}
	}
	bonuses := make(map[string]EquipmentBonus)
	var aura EquipmentBonus
	for id, m := range seats {
		if !finishers[id] {
			continue
		}
		won := team && m.Team > 0 && m.Team == race.WinningTeam
		rule := bonusTable.Character[m.Equipment.ItemIDs["1"]]
		b := EquipmentBonus{}
		roll := func(kind string, bounds [2]int) int {
			if bounds[1] <= bounds[0] {
				return bounds[0]
			}
			sum := sha256.Sum256([]byte(fmt.Sprintf("%s/%s/%s", raceID, id, kind)))
			return bounds[0] + int(binary.BigEndian.Uint32(sum[:4])%uint32(bounds[1]-bounds[0]+1))
		}
		if eligible(rule.Kind, len(seats), ranks[id], finished, team, won, perfect) {
			b.Exp = rule.MulRp1 + roll("character/rp", rule.Exp)
			b.Lucci = rule.MulLucci1 + roll("character/lucci", rule.Lucci)
			if team {
				b.Exp += rule.MulRpTeam
				b.Lucci += rule.MulLucciTeam
				if won {
					aura.Exp = max(aura.Exp, rule.WinTeamRpMul)
					aura.Lucci = max(aura.Lucci, rule.WinTeamLucciMul)
				}
			} else {
				b.Exp += rule.MulRpIndi
				b.Lucci += rule.MulLucciIndi
			}
		}
		pet := bonusTable.Pet[m.Equipment.ItemIDs["21"]]
		flying := bonusTable.FlyingPet[m.Equipment.ItemIDs["52"]]
		b.Exp += roll("pet/rp", pet.Exp) + roll("flying/rp", flying.Exp)
		b.Lucci += roll("pet/lucci", pet.Lucci) + roll("flying/lucci", flying.Lucci)
		bonuses[id] = b
	}
	// Multiple team-wide effects of the same kind use the strongest boost.
	for id, b := range bonuses {
		if seats[id].Team == race.WinningTeam {
			b.Exp += aura.Exp
			b.Lucci += aura.Lucci
			bonuses[id] = b
		}
	}
	return bonuses
}

func eligible(kind string, n, rank, finished int, team, won, perfect bool) bool {
	first, top := rank == 1, rank >= 1 && rank <= 3
	switch kind {
	case "dao", "gamania":
		return true
	case "bazzi", "bazzi2":
		return (n == 8 || kind == "bazzi2" && n >= 4) && (!team && first || won && perfect)
	case "wonwon", "wonwon2":
		return (n == 8 || kind == "wonwon2" && n >= 4) && (!team && first || won)
	case "ethi", "shui", "revaski":
		return !team && first || won
	case "mos":
		return !team && top || won
	case "steve":
		return !team || n == 8 && won && perfect
	case "marid":
		return !team || won
	case "draki":
		return !team && n == 8 && top || won
	case "yeopo":
		return n == 8 && (!team && top || won && perfect)
	case "lodumani", "lodumani2":
		return (n == 8 || kind == "lodumani2" && n >= 4) && finished == 1 && first
	default:
		return false
	}
}

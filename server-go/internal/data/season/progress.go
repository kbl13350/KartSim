package season

// Signal is constructed only at an authoritative settlement or a successful
// server-side account operation. No endpoint accepts arbitrary task increments.
type Signal struct {
	Kind, Track, Key                                                                     string
	Team, Infinite, Item, RP, Tier, Rotation, Flag, Crazy, Club, Finished, Won, AllGoals bool
	Rank, Chapter, Step, Difficulty, Campaign, Grade, Slot, Kart, Balloon                int
	Meters, Amount, Boosts, WaterUses, WaterHits, RocketHits                             int64
}

func (e Signal) matches(rule string) bool {
	switch rule {
	case "":
		return true
	case "Ch_Tier":
		return e.Tier
	case "Ch_Indi":
		return !e.Team
	case "Ch_IndiInfinit":
		return e.Infinite && !e.Team
	case "Ch_TeamInfinit":
		return e.Infinite && e.Team
	case "Type_BBBIndi":
		return e.RP && !e.Team
	case "Ch_RotationMode":
		return e.Rotation
	case "Type_Item":
		return e.Item
	case "Type_SpeedIndi":
		return !e.Item && !e.Team && !e.Infinite
	case "Type_SpeedTeam":
		return !e.Item && e.Team && !e.Infinite
	case "quest_2188":
		return e.Kart == 1644 || e.Kart == 1645
	case "quest_2189":
		return e.Track == "panda_I01"
	case "quest_2190":
		return e.Track == "panda_R02"
	case "quest_2191":
		return e.Balloon == 1509
	default:
		return false
	}
}
func one(ok bool) int64 {
	if ok {
		return 1
	}
	return 0
}

func (t Task) Gain(e Signal) int64 {
	if t.Group == "return" {
		return t.returnGain(e)
	}
	switch t.Kind {
	case 6:
		return one(e.Kind == "campaign" && e.Finished && e.Difficulty >= t.Criterion && (t.Target == 0 || e.Campaign == t.Target))
	case 9:
		return one(e.Kind == "chapter" && e.Chapter == t.Target)
	case 16:
		return one(e.Kind == "expedition")
	}
	if e.Kind != "race" || !e.matches(t.Rule) {
		return 0
	}
	switch t.Kind {
	case 1, 15:
		return 1
	case 2:
		return one(e.Finished)
	case 3:
		return e.Meters
	case 5:
		switch t.Target {
		case 9:
			if t.Criterion == 1 {
				return e.WaterHits
			}
			return e.WaterUses
		case 7:
			if t.Criterion == 1 {
				return e.RocketHits
			}
		}
	}
	return 0
}
func (e Signal) inMode(mode int) bool {
	if e.Kind != "race" {
		return false
	}
	switch mode {
	case 0:
		return true
	case 1:
		return !e.Item && !e.Team && !e.Infinite
	case 2:
		return e.Item && !e.Team
	case 3:
		return !e.Item && e.Team && !e.Infinite
	case 4:
		return e.Item && e.Team
	case 6:
		return e.Item && e.Crazy
	case 7:
		return e.Infinite && !e.Team
	case 8:
		return e.Infinite && e.Team
	case 14:
		return e.Flag
	}
	return false
}
func (t Task) returnGain(e Signal) int64 {
	switch t.Kind {
	case 1, 38:
		return one(e.inMode(t.Game))
	case 2:
		return one(e.inMode(t.Game) && e.Finished)
	case 3:
		if e.inMode(t.Game) {
			return e.Meters
		}
	case 4:
		return one(e.inMode(t.Game) && e.Finished && e.Rank > 0 && e.Rank <= t.Target)
	case 5:
		return one(e.inMode(t.Game) && e.Won)
	case 6:
		if e.inMode(t.Game) {
			return e.Boosts
		}
	case 7:
		return one(e.Kind == "campaign")
	case 8:
		return one(e.Kind == "campaign" && e.Won)
	case 9:
		return one(e.Kind == "campaign" && e.Finished && e.Difficulty >= t.Target)
	case 10:
		return one(e.Kind == "competitive")
	case 11:
		return one(e.Kind == "competitive" && e.Grade > 0 && e.Grade <= t.Target)
	case 12:
		return one(e.Kind == "ranked")
	case 13:
		return one(e.Kind == "practice")
	case 14:
		return one(e.Kind == "practice" && e.AllGoals)
	case 15:
		return one(e.Kind == "story")
	case 16:
		return one(e.Kind == "chapter" && e.Chapter == t.Target)
	case 17:
		return one(e.Kind == "friend")
	case 18:
		return one(e.Kind == "couple")
	case 19:
		return one(e.Kind == "createClub")
	case 20:
		return one(e.Kind == "joinClub")
	case 21:
		if e.Kind == "donation" {
			return e.Amount
		}
	case 23:
		return one(e.Kind == "equipPart" && e.Grade >= t.Grade && (t.Target == 0 || e.Slot == t.Target))
	case 25:
		return one(e.Kind == "scrapKart" && e.Grade >= t.Grade)
	case 27:
		return one(e.Kind == "scrapPart" && e.Grade >= t.Grade)
	case 28:
		return one(e.Kind == "enhance" && e.Grade >= t.Grade)
	case 37:
		return one(e.Kind == "license" && e.Grade >= t.Target)
	}
	return 0
}

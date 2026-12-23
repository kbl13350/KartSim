package career

import (
	"slices"
	"testing"
)

func defaultData(t *testing.T) *Data {
	t.Helper()
	data, err := Default()
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func mustCareer(t *testing.T, data *Data, id int) *Career {
	t.Helper()
	c, ok := data.Career(id)
	if !ok {
		t.Fatalf("career %d missing", id)
	}
	return c
}

func emptyFacts() Facts {
	return Facts{LoginDates: map[string]bool{}, Collected: map[int]map[int]bool{},
		Owned: map[int]map[int]bool{}, Emblems: map[int]bool{}, Counters: map[string]int64{},
		Rewarded: map[int]bool{}}
}

func TestEmbeddedTable(t *testing.T) {
	data := defaultData(t)
	if len(data.Careers) != 1220 || len(data.EmblemIDs) != 495 {
		t.Fatalf("careers %d emblems %d", len(data.Careers), len(data.EmblemIDs))
	}
	// 1293 is repeated in newCareer@cn.xml; the kept row has its item list.
	if c := mustCareer(t, data, 1293); c.ItemCat != 52 || len(c.Items) != 12 {
		t.Fatalf("career 1293 = %+v", c)
	}
	if c := mustCareer(t, data, 863); c.Type != 49 || len(c.Multi) != 3 || c.Emblem != 8643 {
		t.Fatalf("career 863 = %+v", c)
	}
	if c := mustCareer(t, data, 24); c.Date != "03-17" {
		t.Fatalf("career 24 date %q", c.Date)
	}
}

func TestThemeOf(t *testing.T) {
	data := defaultData(t)
	for track, want := range map[string]int{"forest_I01": 1, "forest_I01_rvs": 1, "village_R01": 3,
		"northeu_I04_rvs": 7, "steam_I01": 22, "moonhill_R06": 11, "unknown_X": 0, "fengshen_Z99": 35,
		"panda_I01": 36, "panda_R02": 36, "panda_Z99": 36, "tomb_R06_rvs": 5} {
		if got := data.ThemeOf(track); got != want {
			t.Errorf("ThemeOf(%s) = %d, want %d", track, got, want)
		}
	}
}

func TestRaceGameType(t *testing.T) {
	cases := []struct {
		team, infinite, item bool
		want                 int
	}{{false, false, false, 1}, {true, false, false, 3}, {false, true, false, 9}, {true, true, false, 10},
		{false, false, true, 2}, {true, false, true, 4}}
	for _, c := range cases {
		if got := RaceGameType(c.team, c.infinite, c.item); got != c.want {
			t.Errorf("RaceGameType(%v, %v, %v) = %d", c.team, c.infinite, c.item, got)
		}
	}
}

func TestRaceGameTypes(t *testing.T) {
	cases := map[int][]int{
		0:  {1, 3, 9, 10, 2, 4},
		5:  {1, 3},
		6:  {2, 4},
		1:  {1},
		2:  {2},
		3:  {3},
		4:  {4},
		9:  {9},
		10: {10},
		8:  nil, // item club racing never occurs
	}
	for careerGameType, want := range cases {
		if got := raceGameTypes(careerGameType); !slices.Equal(got, want) {
			t.Errorf("raceGameTypes(%d) = %v, want %v", careerGameType, got, want)
		}
	}
}

func TestEvaluateStatesAndChains(t *testing.T) {
	data := defaultData(t)
	f := emptyFacts()
	// 1 萌新驾到: RP >= 0, done at once; 2 needs 39782 RP and career 1.
	first, second := mustCareer(t, data, 1), mustCareer(t, data, 2)
	if p := data.Progress(first, f); p.State != StateComplete || p.Locked {
		t.Fatalf("career 1 = %+v", p)
	}
	if p := data.Progress(second, f); !p.Locked || p.State != StatePlaying {
		t.Fatalf("career 2 before 1 = %+v", p)
	}
	f.Rewarded[1] = true
	f.Exp = 39_781
	if p := data.Progress(second, f); p.Locked || p.State != StatePlaying || p.Value != 39_781 {
		t.Fatalf("career 2 short of RP = %+v", p)
	}
	f.Exp = 39_782
	if p := data.Progress(second, f); p.State != StateComplete {
		t.Fatalf("career 2 reached = %+v", p)
	}
	if p := data.Progress(first, f); p.State != StateRewarded {
		t.Fatalf("career 1 rewarded = %+v", p)
	}
	if got := data.Points(f.Rewarded); got != first.Point {
		t.Fatalf("points %d", got)
	}
}

func TestRaceCounters(t *testing.T) {
	data := defaultData(t)
	var themed *Career
	for i := range data.Careers {
		c := &data.Careers[i]
		if c.Type == 40 && c.Theme == 1 && c.GameType == 0 && c.Pre == 0 {
			themed = c
			break
		}
	}
	if themed == nil {
		t.Fatal("no first-stage forest win career")
	}
	f := emptyFacts()
	f.Counters[RaceCounter(RaceWin, GameSpeedIndividual, 1)] = themed.Clear - 1
	f.Counters[RaceCounter(RaceWin, GameSpeedTeam, 2)] = 100 // another theme
	if p := data.Progress(themed, f); p.Value != themed.Clear-1 || p.State != StatePlaying {
		t.Fatalf("forest wins = %+v", p)
	}
	f.Counters[RaceCounter(RaceWin, GameInfiniteTeam, 1)] = 1
	if p := data.Progress(themed, f); p.State != StateComplete {
		t.Fatalf("forest wins reached = %+v", p)
	}
	speedOnly := &Career{Type: 42, GameType: 5, Clear: 2}
	f.Counters[RaceCounter(RaceFinish, GameSpeedIndividual, 0)] = 1
	f.Counters[RaceCounter(RaceFinish, GameInfiniteIndividual, 3)] = 5
	if value, _ := data.Value(speedOnly, f); value != 1 {
		t.Fatalf("speed-all finishes %d", value)
	}
	itemOnly := &Career{Type: 42, GameType: 2, Clear: 1}
	if value, tracked := data.Value(itemOnly, f); value != 0 || !tracked {
		t.Fatalf("item finishes %d %v", value, tracked)
	}
	// Item races count for their class, 아이템 전체 (6) and every race (0).
	f.Counters[RaceCounter(RaceFinish, GameItemIndividual, 4)] = 2
	f.Counters[RaceCounter(RaceFinish, GameItemTeam, 0)] = 3
	itemTeam := &Career{Type: 42, GameType: 4, Clear: 1}
	itemAll := &Career{Type: 42, GameType: 6, Clear: 1}
	everyRace := &Career{Type: 42, GameType: 0, Clear: 1}
	for _, c := range []struct {
		career *Career
		want   int64
	}{{itemOnly, 2}, {itemTeam, 3}, {itemAll, 5}, {everyRace, 1 + 5 + 5}, {speedOnly, 1}} {
		if value, _ := data.Value(c.career, f); value != c.want {
			t.Errorf("gameType %d finishes %d, want %d", c.career.GameType, value, c.want)
		}
	}
}

func TestCollectionsEmblemsAndMulti(t *testing.T) {
	data := defaultData(t)
	f := emptyFacts()
	// Kart 99999 and category 4 are not in the dictionary; kart 1644 is
	// embargoed until 2026-12-17 06:00 Beijing.
	f.Collected[3] = map[int]bool{1: true, 2: true, 99999: true, 1644: true}
	f.Collected[1] = map[int]bool{5: true}
	f.Collected[4] = map[int]bool{1: true}
	f.Now = 1797458400000 - 1
	if value, _ := data.Value(&Career{Type: 13}, f); value != 2 {
		t.Fatalf("karts collected %d", value)
	}
	if value, _ := data.Value(&Career{Type: 12}, f); value != 3 {
		t.Fatalf("all collected %d", value)
	}
	f.Now++
	if value, _ := data.Value(&Career{Type: 13}, f); value != 3 {
		t.Fatalf("karts collected after the embargo %d", value)
	}
	delete(f.Collected[3], 1644)
	c1293 := mustCareer(t, data, 1293)
	f.Owned[52] = map[int]bool{102: true, 103: true, 999: true}
	if value, _ := data.Value(c1293, f); value != 2 {
		t.Fatalf("constellation pets %d", value)
	}
	f.Emblems = map[int]bool{8806: true, 8807: true}
	if value, _ := data.Value(&Career{Type: 24}, f); value != 2 {
		t.Fatalf("emblem count %d", value)
	}
	multi := mustCareer(t, data, 863)
	f.Rewarded[multi.Multi[0]] = true
	if p := data.Progress(multi, f); p.Value != 1 || p.State == StateComplete {
		t.Fatalf("multi one of three = %+v", p)
	}
	for _, id := range multi.Multi {
		f.Rewarded[id] = true
	}
	if multi.Pre != 0 {
		f.Rewarded[multi.Pre] = true
	}
	if p := data.Progress(multi, f); p.State != StateComplete {
		t.Fatalf("multi all = %+v", p)
	}
}

func TestLucciZeroDateAndUntracked(t *testing.T) {
	data := defaultData(t)
	f := emptyFacts()
	broke := mustCareer(t, data, 1136)
	f.Lucci = 5
	if data.Reached(broke, f) {
		t.Fatal("lucci-zero career reached with lucci")
	}
	f.Lucci = 0
	if !data.Reached(broke, f) {
		t.Fatal("lucci-zero career not reached at 0")
	}
	birthday := mustCareer(t, data, 24)
	if data.Reached(birthday, f) {
		t.Fatal("date career reached without a sign-in")
	}
	f.LoginDates["03-17"] = true
	if !data.Reached(birthday, f) {
		t.Fatal("date career not reached")
	}
	vip := mustCareer(t, data, 33) // VIP 等级: no such system here
	if p := data.Progress(vip, f); !p.Untracked || p.State != StatePlaying {
		t.Fatalf("untracked career = %+v", p)
	}
}

func TestDistanceCareers(t *testing.T) {
	data := defaultData(t)
	forest := mustCareer(t, data, 250) // 森林郊游 1阶段: 500 km on forest tracks
	if forest.Type != 46 || forest.Theme != 1 || forest.Clear != 5000 {
		t.Fatalf("career 250 = %+v", forest)
	}
	f := emptyFacts()
	f.Counters[RaceCounter(RaceDistance, GameSpeedIndividual, 1)] = 300_000
	f.Counters[RaceCounter(RaceDistance, GameInfiniteTeam, 1)] = 199_999
	f.Counters[RaceCounter(RaceDistance, GameSpeedTeam, 3)] = 1_000_000 // another theme
	if p := data.Progress(forest, f); p.Value != 4999 || p.State != StatePlaying || p.Untracked {
		t.Fatalf("forest distance = %+v", p)
	}
	f.Counters[RaceCounter(RaceDistance, GameSpeedTeam, 1)] = 1
	if p := data.Progress(forest, f); p.Value != 5000 || p.State != StateComplete {
		t.Fatalf("forest distance reached = %+v", p)
	}
	vlog := mustCareer(t, data, 243) // 跑跑vlog 1阶段: 50 km with a replay camera
	f.Counters[CounterCameraDistance] = 50_000
	if p := data.Progress(vlog, f); vlog.Type != 50 || p.Value != 500 || p.State != StateComplete {
		t.Fatalf("camera distance = %+v %+v", vlog, p)
	}
}

func TestLicenseCareers(t *testing.T) {
	data, err := Default()
	if err != nil {
		t.Fatal(err)
	}
	var levels []*Career
	var pro *Career
	for i := range data.Careers {
		switch c := &data.Careers[i]; c.Type {
		case 30:
			levels = append(levels, c)
		case 31:
			pro = c
		}
	}
	if len(levels) != 6 || pro == nil || pro.Clear != 3 {
		t.Fatalf("license careers %d, pro %+v", len(levels), pro)
	}
	f := emptyFacts()
	f.Counters[CounterLicenseLevel] = 2
	for _, c := range levels {
		value, tracked := data.Value(c, f)
		if !tracked || value != 2 || data.Reached(c, f) != (c.Clear <= 2) {
			t.Fatalf("career %d (clear %d): %d %v", c.ID, c.Clear, value, tracked)
		}
	}
	f.Counters[CounterLicensePro] = 3
	if !data.Reached(pro, f) {
		t.Fatal("three PRO licenses not reached")
	}
}

func TestPandaCareersAndRewards(t *testing.T) {
	data := defaultData(t)
	f := emptyFacts()
	f.PracticedTracks = []string{"panda_I01", "panda_R02", "village_R07"}
	f.Counters[ChapterCounter(60)] = 1
	practice, story := mustCareer(t, data, 1362), mustCareer(t, data, 1363)
	if data.Reached(practice, f) || data.Reached(story, f) {
		t.Fatal("unrelated track/chapter counted")
	}
	f.PracticedTracks = append(f.PracticedTracks, "panda_S01")
	f.Counters[ChapterCounter(61)] = 1
	if !data.Reached(practice, f) || !data.Reached(story, f) || practice.Emblem != 8882 {
		t.Fatal("panda completion missing")
	}
	c := mustCareer(t, data, 1348)
	if c.Stock != 19398 || len(c.Reward.Items) != 1 || c.Reward.Items[0].Days != 7 {
		t.Fatalf("reward %+v", c)
	}
}

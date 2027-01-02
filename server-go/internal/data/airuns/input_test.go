package airuns

import (
	"bytes"
	"os"
	"testing"
)

func TestAIRunKartPolicy(t *testing.T) {
	if !KartAllowed(0, "practiceV1", "练习用卡丁车 V1") {
		t.Fatal("practice V1 should be available as kart 0")
	}
	for _, id := range []string{"", "practice4", "practiceblack4", "practiceX"} {
		if KartAllowed(0, id, "练习用卡丁车 V1") {
			t.Fatal("allowed another system kart as practice V1", id)
		}
	}
	if KartAllowed(-1, "practiceV1", "练习用卡丁车 V1") || KartAllowed(0, "practiceV1", "纸箱车") {
		t.Fatal("practice V1 bypassed kart restrictions")
	}
	for _, id := range []string{"dummyBox", "dummyBox_facebook", "dummyBox_facebook2", "tw51167_dummyBox_facebookX"} {
		if KartAllowed(795, id, "神秘车辆") {
			t.Fatal("allowed cardboard kart", id)
		}
	}
	if KartAllowed(123, "renamed", "纸箱车") || KartAllowed(123, "renamed", "紙箱 X") ||
		KartAllowed(65536, "kart", "vehicle") || !KartAllowed(1228, "boxterX", "雷霆 X") ||
		!KartAllowed(50119, "tw50119_pig1", "緞帶肥肥 R4(台服)") {
		t.Fatal("incorrect stock kart policy")
	}
}

func TestAITaiwanKartReplay(t *testing.T) {
	raw := bytes.ReplaceAll(fixture(t, "input.json"), []byte("1587"), []byte("50119"))
	c, err := Parse(raw)
	if err != nil || c.KartID != 50119 {
		t.Fatalf("Taiwan input: %+v %v", c, err)
	}
	if err := ValidateReplay(fixture(t, "taiwan.ksv"), c, 0, 32); err != nil {
		t.Fatalf("Taiwan replay: %v", err)
	}
	c.KartID = 1587
	if ValidateReplay(fixture(t, "taiwan.ksv"), c, 0, 32) == nil {
		t.Fatal("accepted different kart identity")
	}
}

func fixture(t *testing.T, name string) []byte {
	t.Helper()
	b, err := os.ReadFile("../../../../testdata/ai-runs/" + name)
	if err != nil {
		t.Fatal(err)
	}
	return b
}

func TestAIRunInput(t *testing.T) {
	raw := fixture(t, "input.json")
	c, err := Parse(raw)
	if err != nil || c != (Config{"village_R01", 1587, 2, 7, 0, 0, 32}) {
		t.Fatalf("%+v %v", c, err)
	}
	for _, pair := range [][2]string{
		{`"timeMs":16`, `"timeMs":17`}, {`"tick":1`, `"tick":2`},
		{`"action":5`, `"action":999`}, {`"down":true`, `"down":1`},
		{`"edges":`, `"ignored":`}, {`"tickMs":16`, `"tickMs":32`},
		{`"laps":2`, `"laps":0`}, {`"startSlot":0`, `"startSlot":9`},
		{`"speed":7`, `"speed":10`}, {`"p3553"`, `"unknown"`},
	} {
		bad := bytes.ReplaceAll(raw, []byte(pair[0]), []byte(pair[1]))
		if bytes.Equal(raw, bad) {
			t.Fatalf("fixture missing %s", pair[0])
		}
		if _, err := Parse(bad); err == nil {
			t.Errorf("accepted %s", pair[1])
		}
	}
	for _, raw := range [][]byte{nil, []byte("{broken"), bytes.Repeat([]byte(" "), MaxFileBytes+1)} {
		if _, err := Parse(raw); err == nil {
			t.Error("accepted invalid input")
		}
	}
}

// A recording in 8 ms ticks is read at its own tick length, and is another
// 指法 than the same keys in 16 ms ticks.
func TestAIRunInputTickLength(t *testing.T) {
	raw := fixture(t, "input.json")
	swap := func(source []byte, old, next string) []byte {
		t.Helper()
		changed := bytes.ReplaceAll(source, []byte(old), []byte(next))
		if bytes.Equal(source, changed) {
			t.Fatalf("fixture missing %s", old)
		}
		return changed
	}
	fine := swap(swap(raw, `"tickMs":16`, `"tickMs":8`), `"timeMs":16`, `"timeMs":8`)
	c, keys, err := ParseKeys(fine)
	if err != nil || c != (Config{"village_R01", 1587, 2, 7, 0, 0, 16}) {
		t.Fatalf("%+v %v", c, err)
	}
	base, baseKeys, err := ParseKeys(raw)
	if err != nil {
		t.Fatal(err)
	}
	if keys == baseKeys || InputHash(c, keys) == InputHash(base, baseKeys) {
		t.Error("the tick length did not change the hash")
	}
	// A file's times are in its own tick length, and only 16 and 8 are tick lengths.
	for name, bad := range map[string][]byte{
		"16 ms times in an 8 ms file": swap(raw, `"tickMs":16`, `"tickMs":8`),
		"8 ms times in a 16 ms file":  swap(raw, `"timeMs":16`, `"timeMs":8`),
		"4 ms ticks":                  swap(fine, `"tickMs":8`, `"tickMs":4`),
	} {
		if _, err := Parse(bad); err == nil {
			t.Errorf("accepted %s", name)
		}
	}
	if !ValidTick(16) || !ValidTick(8) || ValidTick(4) || ValidTick(0) || ValidTick(32) || MinTickMs > TickMs {
		t.Error("incorrect tick lengths")
	}
}

// The same keys in the same race are the same 指法, whatever else the file says.
func TestAIRunInputHash(t *testing.T) {
	raw := fixture(t, "input.json")
	hash := func(raw []byte, change func(*Config)) string {
		t.Helper()
		c, keys, err := ParseKeys(raw)
		if err != nil {
			t.Fatal(err)
		}
		if change != nil {
			change(&c)
		}
		return InputHash(c, keys)
	}
	same := hash(raw, nil)
	if len(same) != 64 || same != hash(raw, nil) {
		t.Fatalf("unstable hash %q", same)
	}
	for _, pair := range [][2]string{
		{`"raceMs":1`, `"raceMs":2`}, {`"state":"finished"`, `"state":"unfinished"`},
		{`"forwardAccel":999999`, `"forwardAccel":1`}, {`"start":[9999,9999,9999]`, `"start":[1,2,3]`},
		{`,"edges":`, ` , "keys":[2,0], "edges" : `}, {`"track":"village_R01"`, `"track":"VILLAGE_r01"`},
	} {
		other := bytes.ReplaceAll(raw, []byte(pair[0]), []byte(pair[1]))
		if bytes.Equal(raw, other) {
			t.Fatalf("fixture missing %s", pair[0])
		}
		if hash(other, nil) != same {
			t.Errorf("%s changed the hash", pair[1])
		}
	}
	extra := `,{"tick":2,"timeMs":32,"edges":[]}]}`
	for _, pair := range [][2]string{
		{`{"action":8,"down":true},{"action":8,"down":false}`, `{"action":8,"down":true}`},
		{`{"action":2,"down":true},{"action":0,"down":true}`, `{"action":0,"down":true},{"action":2,"down":true}`},
		{`{"action":4,"down":false},{"action":0,"down":false}`, `{"action":4,"down":false},{"action":1,"down":false}`},
		{`,{"action":5,"down":false}]},{"tick":1,"timeMs":16,"edges":[`, `]},{"tick":1,"timeMs":16,"edges":[{"action":5,"down":false},`},
		{"]}]}", "]}" + extra},
	} {
		other := bytes.ReplaceAll(raw, []byte(pair[0]), []byte(pair[1]))
		if bytes.Equal(raw, other) {
			t.Fatalf("fixture missing %s", pair[0])
		}
		if hash(other, nil) == same {
			t.Errorf("%s kept the hash", pair[1])
		}
	}
	for name, change := range map[string]func(*Config){
		"track": func(c *Config) { c.TrackID = "village_R02" }, "kart": func(c *Config) { c.KartID = 1228 },
		"laps": func(c *Config) { c.Laps = 3 }, "speed": func(c *Config) { c.Speed = 4 },
		"booster": func(c *Config) { c.Booster = 1 }, "start slot": func(c *Config) { c.StartSlot = 1 },
	} {
		if hash(raw, change) == same {
			t.Errorf("another %s kept the hash", name)
		}
	}
	if hash(raw, func(c *Config) { c.TrackID = "VILLAGE_r01" }) != same {
		t.Error("the track's letter case changed the hash")
	}
}

func TestAIRunAttachment(t *testing.T) {
	path := os.Getenv("AI_INPUT_FIXTURE")
	if path == "" {
		t.Skip("set AI_INPUT_FIXTURE to check the user's full recording")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	c, err := Parse(raw)
	if err != nil || c.TrackID != "village_R01" || c.KartID != 1587 || c.Laps != 2 || c.DurationMs != 92320 {
		t.Fatalf("%+v %v", c, err)
	}
}

func TestAIRunReplay(t *testing.T) {
	c, _ := Parse(fixture(t, "input.json"))
	for _, f := range []struct {
		name    string
		elapsed int
	}{{"finished.ksv", 32}, {"unfinished.ksv", 0}} {
		raw := fixture(t, f.name)
		if err := ValidateReplay(raw, c, f.elapsed, 32); err != nil {
			t.Fatalf("%s: %v", f.name, err)
		}
		for _, config := range []Config{
			{TrackID: "unknown", KartID: 1587, Speed: 7}, {TrackID: c.TrackID, KartID: 1, Speed: 7},
			{TrackID: c.TrackID, KartID: 1587, Speed: 4}, {TrackID: c.TrackID, KartID: 1587, Speed: 7, StartSlot: 1},
		} {
			if ValidateReplay(raw, config, f.elapsed, 32) == nil {
				t.Error("accepted wrong config")
			}
		}
		if ValidateReplay(raw, c, f.elapsed+16, 32) == nil || ValidateReplay(raw, c, f.elapsed, 10000) == nil {
			t.Error("accepted wrong time")
		}
		for end := 0; end < len(raw); end++ {
			if ValidateReplay(raw[:end], c, f.elapsed, 32) == nil {
				t.Fatalf("accepted truncated replay %d", end)
			}
		}
		raw[len(raw)-1] ^= 1
		if ValidateReplay(raw, c, f.elapsed, 32) == nil {
			t.Error("accepted damaged replay")
		}
	}
}

func TestAIRunPhysicsVersion(t *testing.T) {
	raw := fixture(t, "input.json")
	fine := bytes.ReplaceAll(bytes.ReplaceAll(raw, []byte(`"tickMs":16`), []byte(`"tickMs":8`)), []byte(`"timeMs":16`), []byte(`"timeMs":8`))
	for _, tc := range []struct {
		raw        []byte
		legacyHash string
	}{
		{raw, "35c75367b25beb36b4aebfb7575db154d046d55aaf34d44d29b2728177617cde"},
		{fine, "008bae45f52d8a9aff069471d2ca5b8cfa92df50c57adde86aa731ace334c167"},
	} {
		tag := func(v string) []byte {
			return bytes.Replace(tc.raw, []byte("{"), []byte(`{"physicsVersion":`+v+","), 1)
		}
		for _, input := range [][]byte{tc.raw, tag("1")} {
			c, keys, err := ParseKeys(input)
			if err != nil || InputHash(c, keys) != tc.legacyHash {
				t.Fatalf("legacy hash changed: %s %v", InputHash(c, keys), err)
			}
		}
		c, keys, err := ParseKeys(tag("2"))
		if err != nil || InputHash(c, keys) == tc.legacyHash {
			t.Fatalf("expected distinct V2 input: %v", err)
		}
		for _, bad := range []string{"0", "1.5", "3", `"2"`, "null", "true", "{}"} {
			if _, err := Parse(tag(bad)); err == nil {
				t.Errorf("accepted physicsVersion %s", bad)
			}
		}
	}
}

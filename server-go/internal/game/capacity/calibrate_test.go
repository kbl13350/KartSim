package capacity

import (
	"bytes"
	"encoding/json"
	"testing"
	"time"
)

var testHW = Hardware{OS: "linux", Hostname: "test", LogicalCPUs: 4, UsableCPUs: 4, TotalMemoryMB: 7775}
var epoch = time.Unix(1800000000, 0)

func runProfile(t *testing.T, count int, in Inputs, change func(int, *sample)) (Estimate, error) {
	t.Helper()
	b := new(bytes.Buffer)
	enc := json.NewEncoder(b)
	for i := 0; i < count; i++ {
		yes, no := true, false
		s := sample{Time: epoch.Unix() - int64(count-i)*5, Host: "test", CPUs: 4, Node: "tw", PID: 17198, Players: 220, Rooms: 75, CPU: 18, Busy: 19, Hottest: 21, TxMbps: 18, RSS: 186, Drops: new(int), UDPErrors: new(int), Pending: new(int), WriteFail: &no, WebRTC: &yes}
		if change != nil {
			change(i, &s)
		}
		if err := enc.Encode(s); err != nil {
			t.Fatal(err)
		}
	}
	return Calibrate(b, testHW, in, "tw", epoch)
}
func TestCalibration(t *testing.T) {
	for _, tc := range []struct {
		name       string
		in         Inputs
		want, next int
		change     func(int, *sample)
	}{
		{"healthy", Inputs{UplinkMbps: 1562}, 220, 240, nil},
		{"unknown uplink", Inputs{}, 160, 0, nil},
		{"operator CPU limit", Inputs{UplinkMbps: 1562, PlayersPerCore: 42}, 168, 0, nil},
		{"slow uplink", Inputs{UplinkMbps: 50}, 170, 0, nil},
		{"hot core", Inputs{UplinkMbps: 1562}, 103, 0, func(_ int, s *sample) { s.Hottest = 90 }},
		{"memory bound", Inputs{UplinkMbps: 1562, ReserveMB: 4000}, 159, 0, func(_ int, s *sample) { s.RSS = 5000 }},
		{"brief queue", Inputs{UplinkMbps: 1562}, 220, 240, func(i int, s *sample) {
			if i < 3 {
				*s.Pending = 1
			}
		}},
		{"brief player spike", Inputs{UplinkMbps: 1562}, 200, 216, func(i int, s *sample) {
			if i >= 3 {
				s.Players = 200
			}
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			e, err := runProfile(t, 60, tc.in, tc.change)
			if err != nil || e.Plan.MaxPlayers != tc.want || e.Next != tc.next || e.Mixed < e.Full || e.Full < tc.want || e.Plan.MaxRooms != (tc.want+1)/2 {
				t.Fatalf("%+v %v", e, err)
			}
			if tc.name == "healthy" && (e.Full >= e.Mixed || e.Full < 300 || e.Full > 450 || e.Plan.MaxConnections != 242) {
				t.Fatal(e)
			}
		})
	}
}
func TestCalibrationRejects(t *testing.T) {
	for name, change := range map[string]func(*sample){
		"other host": func(s *sample) { s.Host = "another" },
		"other node": func(s *sample) { s.Node = "hk" },
		"cpus":       func(s *sample) { s.CPUs = 16 },
		"old":        func(s *sample) { s.Time -= 86401 },
		"gap":        func(s *sample) { s.Time -= 10 },
		"future":     func(s *sample) { s.Time += 1000 },
		"restart":    func(s *sample) { s.PID++ },
		"low":        func(s *sample) { s.Players = 20 },
		"missing":    func(s *sample) { s.WriteFail = nil },
		"write":      func(s *sample) { *s.WriteFail = true },
		"queue":      func(s *sample) { *s.Pending = 1 },
		"errors":     func(s *sample) { *s.UDPErrors++ },
		"drops":      func(s *sample) { *s.Drops++ },
		"disabled":   func(s *sample) { *s.WebRTC = false },
		"zero":       func(s *sample) { s.Rooms = 0 },
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := runProfile(t, 60, Inputs{}, func(i int, s *sample) {
				if i >= 50 {
					change(s)
				}
			}); err == nil {
				t.Fatal("accepted bad input")
			}
		})
	}
	for _, n := range []int{0, 59, 721} {
		if _, err := runProfile(t, n, Inputs{}, nil); err == nil {
			t.Fatal(n)
		}
	}
}

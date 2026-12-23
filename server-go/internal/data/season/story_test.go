package season

import "testing"

func TestStoryCatalogReachability(t *testing.T) {
	complete := map[int]bool{}
	pending := len(Story.Chapters)
	for pending > 0 {
		before := pending
		for _, ch := range Story.Chapters {
			if complete[ch.ID] {
				continue
			}
			ready := true
			for _, required := range ch.Required {
				ready = ready && complete[required]
			}
			if !ready {
				continue
			}
			// Enumerate paths through forks. Both alternatives must have a legal
			// route to an ending even though one account can only take one side.
			seen := map[int]bool{}
			var visit func(int, map[int]bool)
			visit = func(id int, path map[int]bool) {
				if path[id] {
					t.Fatalf("cycle %d/%d", ch.ID, id)
				}
				st := ch.Step(id)
				for _, block := range st.Other {
					if path[block] {
						return
					}
				}
				path[id] = true
				seen[id] = true
				for _, candidate := range ch.Steps {
					for _, pre := range candidate.Pre {
						if pre == id {
							visit(candidate.ID, path)
						}
					}
				}
				delete(path, id)
			}
			for _, st := range ch.Steps {
				if len(st.Pre) == 0 {
					visit(st.ID, map[int]bool{})
				}
			}
			if len(seen) != len(ch.Steps) {
				t.Fatalf("unreachable chapter %d: %v", ch.ID, seen)
			}
			complete[ch.ID] = true
			pending--
		}
		if pending == before {
			t.Fatalf("unreachable chapters: %d", pending)
		}
	}
	total, goals := 0, 0
	for _, c := range Story.Chapters {
		for _, s := range c.Steps {
			total++
			if s.Reward == "" {
				t.Fatalf("missing reward %d/%d", c.ID, s.ID)
			}
			if s.Goal > 0 {
				goals++
				continue
			}
			if s.ValidTime(s.Minimum-1) || !s.ValidTime(s.Minimum) || s.Limit > 0 && s.ValidTime(s.Limit+1) || s.Rival > 0 && s.ValidTime(s.Rival) {
				t.Fatalf("bad time bounds %+v", s)
			}
		}
	}
	if len(complete) != 53 || total != 851 || goals != 21 {
		t.Fatal(len(complete), total, goals)
	}
}

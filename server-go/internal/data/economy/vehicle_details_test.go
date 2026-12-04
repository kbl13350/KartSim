package economy

import "testing"

func TestVehicleDetailsCoverageAndValidation(t *testing.T) {
	data, err := DefaultVehicleDetails()
	if err != nil {
		t.Fatal(err)
	}
	if len(data.Vehicles) != 2416 || len(data.MetadataFields) != 13 || len(data.PhysicsFields) != 90 {
		t.Fatalf("coverage: %d/%d/%d", len(data.Vehicles), len(data.MetadataFields), len(data.PhysicsFields))
	}
	for _, vehicle := range data.Vehicles {
		if _, ok := data.Find(vehicle.ID); !ok {
			t.Fatal(vehicle.ID)
		}
		if vehicle.Sources["7"] == "" || len(vehicle.Profile("7")) < 60 {
			t.Fatalf("missing source/values: %s", vehicle.ID)
		}
	}
	changes := EmptyVehicleOverrides()
	changes.Metadata["kartType"] = float64(1)
	if data.Validate("system:practiceKart", changes) == nil {
		t.Fatal("system vehicle category was editable")
	}
	if data.Validate("unknown", EmptyVehicleOverrides()) == nil {
		t.Fatal("unknown identity accepted")
	}
}

func TestRegionalVehicleDefaultsAreIndependent(t *testing.T) {
	data, err := DefaultVehicleDetails()
	if err != nil {
		t.Fatal(err)
	}
	cn, cnOK := data.Find("catalog:3:433")
	tw, twOK := data.Find("catalog:3:55433")
	if !cnOK || !twOK || cn.Identity["title"] != "影刺 HT+" || tw.Identity["title"] != "影刺 HT+(台服)" {
		t.Fatal("CN and TW must have independent named identities")
	}
	if cn.Profile("7")["driftEscapeForce"] != 4800 || tw.Profile("7")["driftEscapeForce"] != 3600 ||
		tw.Sources["7"] != "local-pc-tw-launcher:433" {
		t.Fatal("regional defaults were mixed")
	}
}

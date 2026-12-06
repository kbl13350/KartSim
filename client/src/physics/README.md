# Vehicle parameter rewrite

The two captured CSV tables and 436 launcher overrides are copied into
`data/`. Their origin and hashes are documented in
`../../../recovered/embedded-data/manifest.json`. `release-data.ts` restores
the release's `h10`, `d10` and `hn` exports from these editable files. These
remain the default CN data. The bundled and generated runtime catalogs apply
the audited local PC parameters only to separately selected `(台服)` variants. `bundledVehicleSpecCatalog()`
remains lazy.

## Corrections against the CN client's kart files (2026-12-06)

Three values differ from the captured release on purpose. Each was compared
with the kart's own `param@cn.xml` / `param.xml` in the p3553 CN client.

- **1466 (游侠 V1), `1466:4` and `1466:7`.** The launcher override no longer sets
  `transAccelFactor` 1.8624 and `boostAccelFactor` 1.54. Those are the file's
  raw attributes without the speed baseline (−0.0045 and −0.006). The captured
  server row, the file plus baseline, and the PC table for the same kart all
  give 1.8579 and 1.534, which is what the lookup returns now.
- **1604 (`cottonXUN_20year`), speeds 4 and 7.** `dragFactor` is 0.664
  (`DragFactor='-0.086'` on the 0.75 baseline) instead of 0.71549.
- **`createBodyParamSpec` reads `StartBoosterTime`** when `StartBoosterTimeItem`
  or `StartBoosterTimeSpeed` is absent. Two imported karts carry it
  (`Brutus_Z7` 52001 and `bike25` 50376, 1200 ms; they had 1000). The 15 catalog
  karts whose files carry it already have 1200 in both columns of the tables.

- **1604 again: default parts.** Its rows held the bare kart file values, while
  captured rows of other XUN karts carry the kart's default parts (and the
  garage subtracts them before it adds an equipped part). With its level-11
  parts added: `transAccelFactor` 1.85706 (was 1.4036), `steerConstraint`
  25.156 (24.76), `driftEscapeForce` 4766 (4318), `normalBoosterTime` 3044
  (3080).
- **1486 (阿特密斯 V1), `1486:4` and `1486:7`.** The launcher override no longer
  sets `instAccelGaugeMinUsable` 200; the captured row and the kart file
  (0.2 of a 3 s gauge) give 600.
- **Start boost at other speed levels.** `h6` left `startForwardAccelSpeed` and
  `startForwardAccelItem` at their standard-speed values. The client builds
  them from the level's own forward force, so `speedLevelStartForces`
  (`body-param.ts`) moves them by the kart file's start factor times the
  level's forward-force difference. Official recordings in the CN client made
  at S1 (about 35 karts) and S0 are within 1–2 % of that and 9–25 % away from
  the unadjusted values. `h6` applies it when it is given the kart file: the
  race loader's branch without a flying pet and the time-attack builder pass
  it; the flying-pet branch already recomputed the forces (`W20`). Speeds 4
  and 7, the retro versions and the PC variants are unchanged.

`vehicle-details.json` was regenerated; karts 1466, 1486, 1604, 50376 and 52001
are its only changes. The tests that compare with the private release
extraction (`release-data-builder.test.ts`, `catalog.test.ts`) were not run,
because the extraction is not in this checkout; they will report 1466, 1486
and 1604. `generated/vehicle.js` and `tools/generate-modules.mjs` carry the
same `h6` change by hand, since the generator cannot run here either.

## CN defaults and separate TW variants (2026-12-04)

Original vehicle IDs always retain their CN parameters, names, equipment and
administrator overrides. `resources/taiwan-vehicle-variants.json` adds 765
independent vehicles named `<CN name>(台服)`, selected from the 1,121 audited
matches below. A variant is added only when at least one of the 70 stock
standard-speed fields differs by more than two float32 ULPs. The other 356
matches (250 equal and 106 rounding-only) do not create duplicate vehicles.

Variant IDs are `55000 + lowest matched native TW ID`. Explicit model+paint
mapping resolves their CN base; regional numeric IDs are never interchanged.
The variant reuses its CN model, paint and assembly metadata, but carries its
own verified PC physics, TW item-table passives and administrator settings.
Other model-specific item rules and the 18 unaudited physical fields retain
their existing CN resource behavior. Existing 96 TW imports keep their IDs;
their names use the same `(台服)` suffix. Model-only lookup still resolves the
original CN identity, avoiding ambiguous IDs or renamed CN models.

Regenerate with `tools/import-taiwan-vehicle-variants.mjs` (raw hook + tsx),
then export economy data, admin vehicle directory/details and item-mode data.
All four exports use the same selectable vehicle identities. `--check` on
the importer/exporters detects stale data. These are local audited TW LAON
parameters, not a live official Taiwanese server configuration.

## Local PC restoration (2026-12-04)

`data/pc-tw-launcher.json` contains 70 fields for 1,121 uniquely identified
vehicles from the local TW client's LAON `Launcher.exe`. Of those vehicles,
765 had substantive standard-speed differences, 106 differed only within two
float32 ULPs, and 250 were already identical. The 70 fields include physical
coefficients, feature flags, slot capacities and part locks. They are not 70
independent forces. The 18 other web fields retain their existing values.

Vehicle identity is matched by model **and paint**, not regional numeric ID.
For example, web 游侠 V1 1466 maps to PC 1456. Identical native aliases are
coalesced. Web 592 (`dragon8`) and 777 (`rocket1`) each match conflicting native
records and are deliberately excluded. Unmatched vehicles, system BodyParam
cars, retro versions and unsupported speed types 5/8 retain their existing
profiles. Vehicle names and engine-grade metadata are not replaced.

The extracted `SpeedTypeData` deltas are applied once, after existing upgrade
and part assembly, by `finalizePcVehicleSpeed`. Supported speed types are
0/1/2/3/4/6/7; type 4/6 gauge is 1, and type 6 normal/team booster duration is
2,000,000 ms. Unlike the previous `h6`, the native rules also adjust the item
and speed start forces. Flying-pet start forces add to the PC base; CN resource
start multipliers and item-booster multipliers do not replace verified PC
fields. Explicit administrator changes still take precedence over the base
table. Existing upgrades, pet bonuses and the 18 unsupported fields are not
claimed to be a complete native tuning implementation.

This data is the **local LAON launcher's stock configuration**, not a claim
about the current official Chinese or Taiwanese server. Source identifiers:

- `Launcher.exe` SHA-256:
  `ef8b15bf5f8be2fc0c83fdd8e4a94479972d974a322ca6648c80fbbb582c36fd`.
- `KartRider.exe` file version `1.3570.0.0`, SHA-256:
  `af8e49b96b184cfaa03b011b647282d85a13224d0ba819ddd05d9da7ad402d83`.
- Unpacked native memory image SHA-256:
  `e86ed9342135bc5912d33f52e9f1d586b880b303f13b7f003f7b04411de5ff7c`.

`tools/import-pc-vehicle-physics.mjs` checks the launcher hash, matches live
web resource identities, and imports the independently extracted IL tables.
`tools/pc-physics/extract-stock-oracle.py` separately interprets the native
`PrStartTimeAttack` packet-writing method. The checked-in test fixture is a
hash of its 70 decoded numeric values, **not** an encrypted network packet.
The fixture retains all 1,121 native matches. Runtime tests check the 765
selectable TW variants at seven speeds (5,355 cases), and verify that all
1,121 original IDs retain CN behavior across 21 speed/version combinations.
The backend `vehicle-details.json` is regenerated from the same catalog, so
administrative defaults/reset values and race assembly use the same source.

## Native gravity and collision formulas

The native loader was unpacked in an isolated x86 emulator. These findings
come from `KartRider.exe`, independently of the launcher table and the old web
release. Native coordinates `(x,y,z)` correspond to web `(x,-z,y)`.

| Operation | Recovered native formula / coefficient | Native VA |
| --- | --- | --- |
| World gravity | native `(0,0,-58.80000305175781)` | `0xa18df1`, constant `0x10088a8` |
| Special road gravity | `normal * float32(-9.8) * 6` | `0xa22489`–`0xa224e8` |
| Tire force scale | `mass * float32(9.8)` | `0xa1b970` |
| Suspension spring | `k = mass * abs(gravity.z) * 0.5` | `0xa1b814`–`0xa1b8a1` |
| Suspension damping | positive compression delta: `0`; negative: `k * 0.2` | same setup |
| Wheel force | `k * compression + (compressionDelta / dt) * damping`, projected along body up, plus `mass * gravity` | `0xa23870` |
| Airborne force | `force += mass * gravity / gravityDivisor`; `torque -= 30 * angularVelocity` | `0xa26cdd`–`0xa26d5e` |
| Ordinary wall | `deltaV = -1.5 * vn - unit(vt) * min(1.5 * length(vn), 0.6 * length(vt))`; vertical component of `deltaV` removed | `0xa27a9f`–`0xa27bf6` |
| High contact | `v' = vt - vn * (0.7 * abs(dot(forward, normal)))` | `0xa2777f`–`0xa27813` |
| Car-pair linear impulse | `j = -1.4 * dot(relativeContactVelocity, normal) / (1/mA + 1/mB)`; `deltaV = normal * j / mA` before per-car multipliers | `0xa2a24c`–`0xa2a28a`, `0xa2a3b7` |
| Car-pair angular impulse | inverse-inertia/cross-product response, scale `0.05`, capped at `1.570796012878418` | `0xa2a3f8`–`0xa2a4b9` |

Here `vn = normal * dot(normal, velocity)` and `vt = velocity - vn`.
The ordinary-wall formula is one branch; low-speed steering, angular response,
steep surfaces and car-pair collisions have their own logic. In particular,
`1.5` is an impulse multiplier, not a restitution coefficient of 1.5.

For the car-pair angular branch, let `d` be relative contact velocity, `n` the
center/contact normal, and `rA/rB` the contact offsets from each body center.
The native code chooses `p = unit(d)` when `dot(d,d) >= 6.25`, otherwise `p=n`.
Using the effective inverse-inertia matrices `KA/KB` produced by the native
matrix routines (the same `uE` operation in generated `world.js`), it computes:

```text
D = 1/mA + 1/mB
C = abs(dot(p, cross(KA * cross(rA,p), rA))
      + dot(p, cross(KB * cross(rB,p), rB)))
jAngular = -1.4 * dot(d,p) / (D+C)
deltaOmegaA = 0.05 * KA * cross(rA, p*jAngular)
deltaOmegaA = clampLength(deltaOmegaA, 1.570796012878418)
```

These are pre-multiplier impulses. Float32 rounding occurs after each native
arithmetic operation; the scalar `1.4` and `0.05` have their float32 values.

**These core coefficients and impulse formulas already match the web implementation**,
so their numerical behavior was preserved. One native state branch was missing:
`motionMode=4` permits free orientation and airborne upright recovery, then
requests a reset when ordinary road is reached and the return timer expires.
That branch is restored in `surface-forces.ts`, `orientation-integration.ts`
and `rail-transitions.ts`, from native `0xa26d71`, `0xa297cb`, `0xa218d0` and
`0xa21a6f`. Existing modes retain their behavior.

Vehicle-specific `antiCollideBalance`, drift force,
gauge retention, drag and acceleration use the PC table on the separate TW
variants. `pc-native-kernels.test.ts` compares exact float32 outputs
against original machine-code execution: 160 track contact cases (including
low-speed steering), 40 full suspension-force cases and 40 car-pair impulse
cases, plus 56 airborne force cases and 36 road-return cases (332 native cases
in total). It normalizes only signed zero. The native test harness supplies track
contacts and protected scalar values; it excludes track geometry queries,
event notifications, gauge bookkeeping, rail capture, network behavior and
the car-pair final per-car multipliers. The road-return cases supply the
ordinary-road query result and cover modes 0/1/2/3/4/6; mode 5's existing route
association behavior remains covered by the older release tests. This is not
full-game parity evidence.

Reproduce with the local private audit inputs available:

```sh
node --import ./src/physics/node-raw-test-hook.mjs --import tsx tools/import-pc-vehicle-physics.mjs --check
python tools/pc-physics/extract-stock-oracle.py
python tools/pc-physics/extract-native-oracle.py
node --import ./src/physics/node-raw-test-hook.mjs --import tsx --test src/physics/pc-vehicle-parameters.test.ts src/physics/pc-native-kernels.test.ts src/physics/managed-vehicle.test.ts
node --import ./src/physics/node-raw-test-hook.mjs --import tsx tools/export-admin-vehicle-details.mjs --check
```

Extraction requires `dnfile`, `dncil` and `unicorn`; the checked-in fixtures
let the TypeScript tests run without those packages or the private client.
Full module generation and the older release-oracle tests additionally need
the original private `recovered/` directory, which is absent in this checkout.

## APIs

- `parseKartSpecCsv(text)` validates all 91 columns, CSV quoting, row IDs,
  speeds, duplicate keys and the original f32/u8/u16/i32 numeric types.
- `VehicleSpecCatalog.lookup(itemId, speed, version)` rewrites `ek`: it first
  checks the captured CN table, then the supplemental table, applies the
  launcher overrides, and falls back to speed 7 with a source suffix.
- `VehicleSpecCatalog.createVehicleParameters(vehicle, speed, body, version)`
  rewrites `JI`: regular cars use the catalog; four known system identities
  use a BodyParam resource and the standard speed 7 baseline.
- `createBodyParamSpec(attributes, speed, version)` rewrites the `pS` field
  combination, including boolean strings, f32 rounding, booster sentinel and
  tuned start-acceleration factors.
- `speedTypeEntry(version, speed)` rewrites `r7`, including every baseline
  field, display name, drift-gauge flag and source line metadata.
- `bundledVehicleSpecCatalog()` builds a cached catalog from the local data
  files. Vite imports the CSV and override JSON as raw source text.
- `buildReleaseVehicleData()` rebuilds the original exported strings and Map,
  including Map iteration order and its shared object reference.

The original `vehicle-physics-overrides.mjs` is a 250 KB single-line Map
initializer. `data/vehicle-physics-overrides.json` stores its final 436 key
values as formatted data. JSON cannot express the original shared object for
`1466:4` and `1466:7`, so `data/vehicle-physics-aliases.json` records that
reference. Run `node src/physics/extract-release-data.mjs` to regenerate the
editable files from the hash-checked release extraction. `default-exceed.ts`
expresses the p3553 preset and part-grade calculation as maintainable functions.

## Parity and integration

`catalog.test.ts` checks original CN identities against the immutable recovered
release bundle, so generated overrides cannot become a circular test oracle.
It compares both parsed tables row for row, every available 4/7 lookup against
the original `ek`, representative speed/version fallbacks, all supported speed
baseline fields against `r7`, two BodyParam samples at every supported
speed/version against the isolated release `pS`, and system car cases against
`JI`. It parses real `practiceX` and `practiceblack0` BodyParam XML extracted
from p3553 and compares both `pS` and `JI` results to the release. It also
checks the generated module's override seam. `release-data-builder.test.ts`
compares the CSV bytes, every Map key, field, number, key order and object alias
against the immutable release extraction, then checks the generated data seam.
Run:

```sh
npm test
```

`qw`, `ek`, `r7`, `pS` and `JI` are connected through generator overrides.
Generated `data.js` re-exports the three handwritten data exports. Node tests
register `node-raw-test-hook.mjs` to read Vite `?raw` imports; production builds
use Vite's own loader. Generated `vehicle.js` imports the readable parser and
builds one `VehicleSpecCatalog` from its existing `mS`, `wS` and `hn` tables.
This avoids parsing the data a second time. The release oracle for `r7` and the vehicle
functions is extracted from the immutable downloaded bundle, independent of
these generated overrides. The p3553 XML files are normalized to the release
parser's UTF-16 input before comparison. Malformed-input diagnostic text is
not byte-for-byte identical. Vehicle physics simulation itself is a separate
rewrite task.

In `ek`'s fallback, the requested speed/version checks the SpeedType table and
adds a source suffix. The spec itself comes from the car's speed-7 row; no
target-speed baseline numbers are added. This is confirmed by whole-object
differential assertions, not only source-label comparisons.

## Item-race overlays

`item-race-tuning.ts` adjusts the spec of an item-race (道具赛) kart after the
lookup above; the generated race loader (`A40`, marker `item-mode(p3p)` in
`tools/generate-modules.mjs`) calls `itemRaceVehicleSpec(spec, drivingMode,
kartParameter, flyingPetId)` with the kart's own `param@cn.xml` (else
`param.xml`) document it already loaded. For every other driving mode the spec
object is returned unchanged, so the captured tables, `ek`/`JI` and the parity
tests above are untouched.

- `boostAccelFactorOnlyItem`: the captured CN table has 1.5 on every row; the
  kart XML's `BoosterAccelFactorItem` (1.6–1.8 on over 300 catalog karts)
  replaces it for legacy/unmatched cars, with the BodyParam precedence
  (`BoostAccelFactorOnlyItem` first). PC-mapped cars retain their verified field.
- `itemBoosterTime`: flying pets in tune group 204 (`EnchanterAddSpec
  itemBoosterTime='250'`) add 250 ms. `data/item-race-tuning.json` holds the
  flying-pet groups of `etc_/itemTable@cn.xml` and the group specs of
  `zeta_/cn/enchant/enchant.xml`; regenerate it with
  `node src/physics/extract-item-race-tuning.mjs` (`--check` reports a stale
  file). Only `itemBoosterTime` is applied; the other groups (team booster,
  acceleration, cornering) would change speed races.

`item-race-tuning.test.ts` re-exports the JSON from `recovered/data-full`,
checks every catalog kart's factor against its parameter file, and checks the
generated loader line.

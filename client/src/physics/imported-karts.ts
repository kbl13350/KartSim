import { createBodyParamSpec, type BodyParamInput } from "./body-param";
import type { VehicleSpecResult } from "./catalog";
import { applyDefaultExceed } from "./default-exceed";

// Physics attributes from kart_/<name>/param@cn.xml. Garage lookups run
// synchronously before the model loader has read the kart's XML.
const xun = {
  ForwardAccelForce: "154", BackwardAccelForce: "100",
  CornerDrawFactor: "0.072", DriftLeanFactor: "-0.01",
  chargeBoostBySpeed: "350", draftTick: "2000", draftMulAccelFactor: "1.10",
  driftBoostTick: "500", UseTransformBooster: "true",
  dualBoosterTickMin: "20", dualBoosterTickMax: "30",
  dualMulAccelFactor: "1.07", dualTransLowSpeed: "100",
  wallCollGaugeCooldownTime: "3.0", wallCollGaugeMinVelLoss: "50",
  wallCollGaugeMaxVelLoss: "200",
};

const item = {
  ...xun,
  DragFactor: "-0.083", DriftEscapeForce: "1417", driftBoostMulAccelFactor: "1.31",
  // As for the CSV cars, itemRaceVehicleSpec reads BoosterAccelFactorItem
  // from the loaded BodyParam only when the race is an item race.
  TransAccelFactor: "1.4019",
  StartForwardAccelFactorItem: "1.9", StartBoosterTimeItem: "1550",
  SpecialSlotCapacity: "2", ItemSlotCapacity: "3", DriftMaxGauge: "-300",
  NormalBoosterTime: "-141", TeamBoosterTime: "-500",
  wallCollGaugeMinVelBound: "160", useExtendedAfterBoosterMore: "true",
  defaultExceedType: "1", defaultEngineType: "1", defaultHandleType: "11",
  defaultWheelType: "1", defaultBoosterType: "1",
};

const speed = {
  ...xun,
  DragFactor: "-0.086", DriftEscapeForce: "1720", driftBoostMulAccelFactor: "1.42",
  StartForwardAccelFactorSpeed: "1.7", StartBoosterTimeSpeed: "1500",
  BoostAccelFactor: "1.54", DriftGaguePreservePercent: "0.6",
  SpeedSlotCapacity: "2", TeamBoosterTime: "-150",
  wallCollGaugeMinVelBound: "200", useExtendedAfterBoosterMore: "false",
  defaultEngineType: "11", defaultHandleType: "11",
  defaultWheelType: "11", defaultBoosterType: "11",
};

const bodies: Record<number, BodyParamInput> = {
  1639: { ...item, SteerConstraint: "2.51" }, // magmaXUN
  1640: { // AstraXUN_diamond
    ...speed, DragFactor: "-0.087", SteerConstraint: "2.71", CornerDrawFactor: "0.073",
    DriftEscapeForce: "1824", TransAccelFactor: "1.4096",
    StartForwardAccelFactorSpeed: "1.8", StartBoosterTimeSpeed: "1400",
    DriftMaxGauge: "-500", NormalBoosterTime: "128", TeamBoosterTime: "-140",
    DriftGaguePreservePercent: "0.7", PartsCoatingLock: "true",
    defaultExceedType: "11", defaultEngineType: "21", defaultHandleType: "21",
    defaultWheelType: "21", defaultBoosterType: "21",
  },
  1641: { // AstraXUN_gold
    ...item, SteerConstraint: "2.44", PartsCoatingLock: "true",
    defaultEngineType: "11", defaultHandleType: "21",
    defaultWheelType: "11", defaultBoosterType: "11",
  },
  1642: { ...item, SteerConstraint: "2.5" }, // strollerXUN
  1643: { // hobbyhorseXUN
    ...speed, SteerConstraint: "2.56", TransAccelFactor: "1.4078",
    DriftMaxGauge: "-520", NormalBoosterTime: "74", defaultExceedType: "2",
  },
  1644: { // bamboocarXUN
    ...speed, SteerConstraint: "2.5", TransAccelFactor: "1.40815",
    DriftMaxGauge: "-500", NormalBoosterTime: "88", defaultExceedType: "4",
  },
  1645: { ...item, SteerConstraint: "2.5" }, // bambooboardXUN
  1646: { ...item, SteerConstraint: "2.53" }, // rudolfXUN_gold
  1647: { // redsheepXUN
    ...speed, SteerConstraint: "2.6", TransAccelFactor: "1.4082", DriftEscapeForce: "1724",
    DriftMaxGauge: "-510", NormalBoosterTime: "78", defaultExceedType: "3",
  },
};

/** Supply only the two native CN rows. The race loader applies other speed deltas. */
export function importedKartSpec(id: number, speedType: number): VehicleSpecResult | undefined {
  const body = bodies[id];
  if (!body || (speedType !== 4 && speedType !== 7)) return undefined;
  const spec = applyDefaultExceed(createBodyParamSpec(body, speedType));
  // The charger is defined by the exceed preset, not the BodyParam itself.
  spec.vehicleFunctionChargerBranchValue = spec.chargerSystemBoosterUseCount;
  return { spec, source: "param@cn.xml+default-exceedspec" };
}

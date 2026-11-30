import { KartEnvironment, ACTIONS } from './simulator.mjs';

// Instrument the environment without changing its physics or checkpoint fingerprint.
// Each row covers the actual interval for one decision, including a shortened finish.
export async function createRecordedEnvironment(config) {
  const env = await KartEnvironment.create(config);
  const reset = env.reset.bind(env), step = env.step.bind(env), replay = env.replay.bind(env);
  const handleCommand = env.vehicle.handleDrivingCommand;
  let samples = [], commands = [], startOffset = 0, captureAt = null;
  env.vehicle.handleDrivingCommand = function(command, input) {
    if (captureAt !== null) commands.push({ timeMs: captureAt, ...command });
    return handleCommand.call(this, command, input);
  };
  env.reset = (offset = 0) => {
    samples = []; commands = []; startOffset = offset;
    return reset(offset);
  };
  env.step = action => {
    const start = env.elapsed;
    captureAt = start;
    try {
      const result = step(action);
      samples.push([start, env.elapsed, action]);
      return result;
    } finally { captureAt = null; }
  };
  env.replay = (includePoses = true) => ({ ...replay(includePoses),
    controls: {
      format: 'kart-ai-controls-v1', source: 'simulator-decisions', complete: includePoses,
      startOffset, columns: ['startMs', 'endMs', 'actionId'],
      definitions: ACTIONS.map((a, id) => ({ id, name: a.name, forward: a.forward || 0,
        reverse: a.reverse || 0, steer: a.steer, drift: !!a.drift, boost: !!a.boost })),
      samples: includePoses ? samples.slice() : samples.slice(-600),
      commands: includePoses ? commands.slice() : commands.filter(c => c.timeMs >= (samples.at(-600)?.[0] ?? 0)),
    } });
  return env;
}

/** Resolve a replay track id, including a virtual-wall suffix, to its native model. */
export function replayTrackBase(trackId) {
  return String(trackId ?? '').split('-vw-')[0];
}

export function conventionalTrackAsset(trackId) {
  const id = replayTrackBase(trackId);
  const reverse = /_rvs$/i.test(id);
  const folder = reverse ? id.slice(0, -4) : id;
  return {
    trackId: id,
    reverse,
    path: `track_/${folder}/${reverse ? 'track_rvs.1s' : 'track.1s'}`,
  };
}

export async function resolveTrackAsset(library, trackId) {
  const fallback = conventionalTrackAsset(trackId);
  let catalog = [];
  try {
    catalog = await library?.timeAttackTrackCatalog?.() ?? [];
  } catch {
    // Replay data must remain viewable even when the optional picker catalog cannot be read.
  }
  const match = catalog.find(row =>
    String(row?.id ?? '').toLowerCase() === fallback.trackId.toLowerCase());
  return match?.path
    ? { trackId: fallback.trackId, reverse: Boolean(match.reverse) || fallback.reverse, path: match.path }
    : fallback;
}

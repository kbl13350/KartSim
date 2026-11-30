import { Inflate, deflate } from "pako";
import { decodeKsvFile, type KsvCompression } from "../game/ghost/ksv-codec";

export const MAX_REPLAY_FILE_BYTES = 8 * 1024 * 1024;
const MAX_BODY_BYTES = 32 * 1024 * 1024;

/** Bounded decompression for player-supplied files, also used by the local AI lab. */
export const replayCompression: KsvCompression = {
  deflate(bytes, options) { return deflate(bytes, { level: options.level as 9 }); },
  inflate(bytes) {
    const decoder = new Inflate();
    const chunks: Uint8Array[] = [];
    let size = 0;
    decoder.onData = chunk => {
      if (!(chunk instanceof Uint8Array)) throw new Error("KSV 解压数据类型无效。");
      size += chunk.length;
      if (size > MAX_BODY_BYTES) throw new Error("KSV 解压后不能超过 32 MB。");
      chunks.push(chunk);
    };
    decoder.push(bytes, true);
    if (decoder.err) throw new Error("KSV 压缩数据损坏。");
    const result = new Uint8Array(size);
    let offset = 0;
    for (const chunk of chunks) { result.set(chunk, offset); offset += chunk.length; }
    return result;
  },
};

export function decodeReplayFile(bytes: Uint8Array) {
  if (bytes.length < 10 || bytes.length > MAX_REPLAY_FILE_BYTES) throw new Error("KSV 文件无效或超过 8 MB。");
  if (new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength).getUint32(0, true) > MAX_BODY_BYTES)
    throw new Error("KSV 解压后不能超过 32 MB。");
  let lastError: unknown;
  for (const zCeiling of [1500, 3000]) {
    try {
      const recording = decodeKsvFile(bytes, zCeiling, replayCompression);
      if (recording.players.length < 1 || recording.players.length > 8 || recording.records.length !== recording.players.length)
        throw new Error("KSV 车手和轨迹数量无效。");
      for (const record of recording.records) {
        if (record.stamps.length < 2 || record.stamps.length > 60000) throw new Error("KSV 轨迹帧数无效。");
        let previous = -1;
        for (const stamp of record.stamps) {
          if (stamp.time < previous || stamp.time < 0) throw new Error("KSV 时间轴无效。");
          previous = stamp.time;
        }
        if (previous <= 0) throw new Error("KSV 没有可播放的时间轴。");
      }
      return { recording, zCeiling };
    } catch (error) { lastError ??= error; }
  }
  throw lastError;
}

export function replayFilename(trackId: string, riderName: string, elapsedMs: number): string {
  const clean = (value: string) => value.replace(/[\x00-\x1f\x7f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]/g, "_").replace(/^[. ]+|[. ]+$/g, "").slice(0, 60) || "replay";
  return `${clean(trackId)}_${clean(riderName)}_${Math.max(0, Math.round(elapsedMs))}ms.ksv`;
}

export function downloadReplayFile(bytes: Uint8Array, filename: string): void {
  const url = URL.createObjectURL(new Blob([Uint8Array.from(bytes)], { type: "application/octet-stream" }));
  const link = document.createElement("a");
  link.href = url; link.download = filename; link.hidden = true;
  document.body.append(link);
  try { link.click(); } finally { link.remove(); setTimeout(() => URL.revokeObjectURL(url), 60_000); }
}

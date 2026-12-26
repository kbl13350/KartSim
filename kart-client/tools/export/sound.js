// Sound files for a pack: ogg as it is, others as wav, because Unity cannot open flac files at run time.
async function wav(bytes) {
  const sound = await new OfflineAudioContext(2, 1, 44100).decodeAudioData(bytes.slice().buffer), channels = sound.numberOfChannels, length = sound.length * channels * 2;
  const out = new DataView(new ArrayBuffer(44 + length)), text = (at, value) => [...value].forEach((c, i) => out.setUint8(at + i, c.charCodeAt(0)));
  text(0, "RIFF"); out.setUint32(4, 36 + length, true); text(8, "WAVEfmt "); out.setUint32(16, 16, true); out.setUint16(20, 1, true); out.setUint16(22, channels, true);
  out.setUint32(24, sound.sampleRate, true); out.setUint32(28, sound.sampleRate * channels * 2, true); out.setUint16(32, channels * 2, true); out.setUint16(34, 16, true);
  text(36, "data"); out.setUint32(40, length, true);
  for (let channel = 0; channel < channels; channel++) {
    const samples = sound.getChannelData(channel);
    for (let i = 0; i < samples.length; i++) out.setInt16(44 + (i * channels + channel) * 2, Math.max(-1, Math.min(1, samples[i])) * 32767, true);
  }
  return new Uint8Array(out.buffer);
}

export async function packedSound(pack, path, bytes) {
  const ogg = path.endsWith(".ogg");
  return { path, ogg, data: pack.blob(ogg ? new Uint8Array(bytes) : await wav(new Uint8Array(bytes))) };
}

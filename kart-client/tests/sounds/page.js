// Runs in the web client's page before it starts and writes down everything it plays (tests/sounds/names.py puts the songs' names before it):
// [ms, "start" | "stop" | "end" | "gain" | "element", name, …]. js:__say("text") adds a mark, js:__heard() gives the list.
(() => {
  const list = [], begun = performance.now(), named = new WeakMap(), leads = new WeakMap(), owner = new WeakMap();
  const say = (...what) => list.push([Math.round(performance.now() - begun), ...what]);
  globalThis.__say = text => { say("mark", text); return ""; };
  globalThis.__heard = () => JSON.stringify(list.splice(0));
  const nameOf = buffer => {
    if (!buffer) return "nothing";
    let best, off = 0.03;
    for (const [name, seconds, channels] of globalThis.__songs) if (Math.abs(seconds - buffer.duration) < off && channels === buffer.numberOfChannels) [best, off] = [name, Math.abs(seconds - buffer.duration)];
    return best ?? `? ${buffer.duration.toFixed(3)} s ${buffer.numberOfChannels}`;
  };
  const connect = AudioNode.prototype.connect;
  AudioNode.prototype.connect = function (to, ...more) { leads.set(this, to); if (named.has(this) && to?.gain) owner.set(to.gain, named.get(this)); return connect.call(this, to, ...more); };
  const { start, stop } = AudioBufferSourceNode.prototype, make = BaseAudioContext.prototype.createBufferSource;
  BaseAudioContext.prototype.createBufferSource = function () { const source = make.call(this); named.set(source, { name: "", playing: false }); return source; };
  AudioBufferSourceNode.prototype.start = function (...when) {
    const one = named.get(this);
    [one.name, one.playing] = [nameOf(this.buffer), true];
    say("start", one.name, this.loop ? "loop" : "once", one.gain ?? 1);
    this.addEventListener("ended", () => { if (one.playing) say("end", one.name); one.playing = false; });
    return start.apply(this, when);
  };
  AudioBufferSourceNode.prototype.stop = function (...when) { const one = named.get(this); if (one.playing) say("stop", one.name); one.playing = false; return stop.apply(this, when); };
  const set = AudioParam.prototype.setValueAtTime;
  AudioParam.prototype.setValueAtTime = function (value, when) {
    const one = owner.get(this);
    if (one) { one.gain = +value.toFixed(4); if (one.playing) say("gain", one.name, one.gain); }
    return set.call(this, value, when);
  };
  const play = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () { say("element", this.tagName, this.muted ? "muted" : this.volume, this.duration || 0, this.src.slice(0, 60)); return play.call(this); };
})();

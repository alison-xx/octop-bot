/**
 * Voice-call audio worklets (run on the audio rendering thread, so a call
 * keeps going in a background tab where timers are throttled).
 *
 * vc-capture  — microphone in; posts 20 ms Float32 blocks at the context rate
 *               (silence when the input is missing) for the page to resample
 *               to 16 kHz and send.
 * vc-playback — the Bot's voice out; a small jitter buffer fed by the page
 *               ({type:"push", samples}), flushed instantly ({type:"flush"}).
 *               Posts {type:"level", rms, buffered} every ~50 ms.
 */

class VoiceCallCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.size = Math.max(128, Math.round(sampleRate * 0.02));
    this.buffer = new Float32Array(this.size);
    this.fill = 0;
  }

  process(inputs, outputs) {
    const input = inputs[0] && inputs[0][0];
    const length = input
      ? input.length
      : outputs[0] && outputs[0][0]
      ? outputs[0][0].length
      : 128;
    for (let i = 0; i < length; i++) {
      this.buffer[this.fill++] = input ? input[i] : 0;
      if (this.fill === this.size) {
        const block = this.buffer.slice(0);
        this.port.postMessage({ type: "chunk", samples: block }, [
          block.buffer,
        ]);
        this.fill = 0;
      }
    }
    return true;
  }
}

class VoiceCallPlayback extends AudioWorkletProcessor {
  constructor() {
    super();
    this.capacity = Math.round(sampleRate * 30);
    this.ring = new Float32Array(this.capacity);
    this.read = 0;
    this.write = 0;
    this.count = 0;
    this.primed = false;
    // Start a reply once 80 ms are queued; play a shorter tail if no more comes.
    this.prebuffer = Math.round(sampleRate * 0.08);
    this.sincePush = 0;
    this.levelEvery = Math.round(sampleRate * 0.05);
    this.sinceLevel = 0;
    this.sumSquares = 0;
    this.samples = 0;
    this.port.onmessage = (event) => {
      const data = event.data || {};
      if (data.type === "push" && data.samples) this.push(data.samples);
      else if (data.type === "flush") this.flush();
    };
  }

  push(samples) {
    for (let i = 0; i < samples.length; i++) {
      if (this.count === this.capacity) {
        this.read = (this.read + 1) % this.capacity;
        this.count--;
      }
      this.ring[this.write] = samples[i];
      this.write = (this.write + 1) % this.capacity;
      this.count++;
    }
    this.sincePush = 0;
  }

  flush() {
    this.read = this.write;
    this.count = 0;
    this.primed = false;
    this.port.postMessage({ type: "level", rms: 0, buffered: 0 });
  }

  process(_inputs, outputs) {
    const output = outputs[0];
    const channel = output[0];
    if (!channel) return true;
    this.sincePush += channel.length;
    if (
      !this.primed &&
      this.count > 0 &&
      (this.count >= this.prebuffer || this.sincePush >= this.prebuffer)
    ) {
      this.primed = true;
    }
    for (let i = 0; i < channel.length; i++) {
      let sample = 0;
      if (this.primed && this.count > 0) {
        sample = this.ring[this.read];
        this.read = (this.read + 1) % this.capacity;
        this.count--;
      }
      channel[i] = sample;
      this.sumSquares += sample * sample;
    }
    if (this.primed && this.count === 0) this.primed = false;
    for (let c = 1; c < output.length; c++) output[c].set(channel);
    this.samples += channel.length;
    this.sinceLevel += channel.length;
    if (this.sinceLevel >= this.levelEvery) {
      this.port.postMessage({
        type: "level",
        rms: Math.sqrt(this.sumSquares / Math.max(1, this.samples)),
        buffered: this.count / sampleRate,
      });
      this.sinceLevel = 0;
      this.sumSquares = 0;
      this.samples = 0;
    }
    return true;
  }
}

registerProcessor("vc-capture", VoiceCallCapture);
registerProcessor("vc-playback", VoiceCallPlayback);

/**
 * Yukikoe 0.7.5 — Browser Audio Recorder Engine 0.1
 * AudioWorkletProcessor: captures microphone audio, downmixes to mono in real time,
 * buffers into 4096-sample chunks, computes RMS, and transfers zero-copy ArrayBuffers.
 *
 * CSP-safe: loaded via audioContext.audioWorklet.addModule(url) without inline code or eval.
 */

class YukikoeCaptureProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const chunkSize =
      options && options.processorOptions && Number.isInteger(options.processorOptions.chunkSize)
        ? Math.max(512, options.processorOptions.chunkSize)
        : 4096;

    this._chunkSize = chunkSize;
    this._buffer = new Float32Array(this._chunkSize);
    this._offset = 0;
    this._stopped = false;

    this.port.onmessage = (event) => {
      const msg = event && event.data;
      if (!msg || typeof msg !== "object") return;
      if (msg.type === "stop") {
        this._flush();
        this._stopped = true;
        this.port.postMessage({ type: "flushed" });
      }
    };
  }

  _flush() {
    if (this._offset === 0) return;
    const chunk = this._buffer.slice(0, this._offset);
    let sumSq = 0;
    for (let i = 0; i < chunk.length; i += 1) {
      const v = chunk[i];
      sumSq += v * v;
    }
    const rms = Math.min(1, Math.sqrt(sumSq / chunk.length));
    this.port.postMessage({ type: "chunk", samples: chunk, rms }, [chunk.buffer]);
    this._offset = 0;
  }

  process(inputs) {
    if (this._stopped) {
      return false;
    }

    const input = inputs[0];
    if (!input || input.length === 0) {
      return true;
    }

    const numChannels = input.length;
    const frameCount = input[0].length;
    const invChannels = 1.0 / numChannels;

    for (let i = 0; i < frameCount; i += 1) {
      let acc = 0;
      for (let ch = 0; ch < numChannels; ch += 1) {
        const s = input[ch][i];
        if (Number.isFinite(s)) {
          acc += s;
        }
      }
      let monoSample = acc * invChannels;
      if (monoSample > 1) monoSample = 1;
      else if (monoSample < -1) monoSample = -1;

      this._buffer[this._offset] = monoSample;
      this._offset += 1;

      if (this._offset >= this._chunkSize) {
        this._flush();
      }
    }

    return true;
  }
}

registerProcessor("yukikoe-capture-processor", YukikoeCaptureProcessor);

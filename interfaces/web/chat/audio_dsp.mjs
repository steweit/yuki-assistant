/**
 * Yukikoe 0.7.5 — Browser Audio Recorder Engine 0.1
 * Pure DSP module (browser & Node.js compatible, zero dependencies).
 *
 * Pipeline:
 *   Multichannel Float32 -> Mono Float32 -> Anti-Aliased Resampling (16 kHz)
 *   -> Clipped Signed 16-bit PCM -> Standard 44-byte RIFF/WAVE ArrayBuffer.
 */

export const TARGET_SAMPLE_RATE = 16000;
export const TARGET_CHANNELS = 1;
export const TARGET_BITS_PER_SAMPLE = 16;
export const WAV_HEADER_BYTES = 44;

export const DEFAULT_MAX_DURATION_MS = 60_000;
export const MIN_DURATION_MS = 300;
export const MAX_ALLOWED_DURATION_MS = 300_000; // 5 minutes documented hard ceiling
export const DEFAULT_MAX_MEMORY_BYTES = 24 * 1024 * 1024; // 24 MiB raw Float32 budget

// 6th-order Butterworth low-pass Q factors: 1 / (2 * cos((2k + 1) * pi / 12)), k = 0, 1, 2
const BUTTERWORTH_6TH_Q = Object.freeze([0.5176380902050415, 0.7071067811865476, 1.9318516525781366]);

/**
 * Replace non-finite values with 0 and clamp to [-1, 1].
 * @param {number} sample
 * @returns {number}
 */
export function sanitizeSample(sample) {
  if (!Number.isFinite(sample)) {
    return 0;
  }
  if (sample > 1.0) return 1.0;
  if (sample < -1.0) return -1.0;
  return sample;
}

/**
 * Compute RMS amplitude in [0, 1], ignoring non-finite values.
 * @param {Float32Array | ArrayLike<number>} samples
 * @returns {number}
 */
export function computeRms(samples) {
  if (!samples || samples.length === 0) {
    return 0;
  }
  let sumSq = 0;
  let count = 0;
  for (let i = 0; i < samples.length; i += 1) {
    const v = samples[i];
    if (Number.isFinite(v)) {
      const clamped = v > 1 ? 1 : v < -1 ? -1 : v;
      sumSq += clamped * clamped;
      count += 1;
    }
  }
  if (count === 0) return 0;
  return Math.min(1, Math.sqrt(sumSq / count));
}

/**
 * Downmix one or more Float32 channels into a single mono Float32Array.
 * Non-finite samples are treated as 0 and values are clamped to [-1, 1].
 * @param {Float32Array | Array<Float32Array>} input
 * @returns {Float32Array}
 */
export function downmixToMono(input) {
  if (input instanceof Float32Array) {
    const out = new Float32Array(input.length);
    for (let i = 0; i < input.length; i += 1) {
      out[i] = sanitizeSample(input[i]);
    }
    return out;
  }

  if (!Array.isArray(input) || input.length === 0) {
    throw new TypeError("downmixToMono expects a Float32Array or a non-empty array of Float32Array channels.");
  }

  const numChannels = input.length;
  let length = Infinity;
  for (let ch = 0; ch < numChannels; ch += 1) {
    const buf = input[ch];
    if (!(buf instanceof Float32Array)) {
      throw new TypeError(`Channel ${ch} must be a Float32Array.`);
    }
    if (buf.length < length) {
      length = buf.length;
    }
  }

  if (!Number.isFinite(length) || length === 0) {
    return new Float32Array(0);
  }

  const mono = new Float32Array(length);
  if (numChannels === 1) {
    const c0 = input[0];
    for (let i = 0; i < length; i += 1) {
      mono[i] = sanitizeSample(c0[i]);
    }
    return mono;
  }

  const invChannels = 1.0 / numChannels;
  for (let i = 0; i < length; i += 1) {
    let acc = 0;
    for (let ch = 0; ch < numChannels; ch += 1) {
      acc += sanitizeSample(input[ch][i]);
    }
    mono[i] = sanitizeSample(acc * invChannels);
  }
  return mono;
}

/**
 * Merge an array of Float32Array chunks into a single Float32Array while enforcing maxSamples.
 * @param {Array<Float32Array>} chunks
 * @param {number} [maxSamples=Infinity]
 * @returns {Float32Array}
 */
export function mergeFloat32Chunks(chunks, maxSamples = Infinity) {
  if (!Array.isArray(chunks)) {
    throw new TypeError("mergeFloat32Chunks expects an array of Float32Array.");
  }
  let total = 0;
  for (let i = 0; i < chunks.length; i += 1) {
    const c = chunks[i];
    if (c && c.length > 0) {
      total += c.length;
    }
  }
  const limit = Number.isFinite(maxSamples) && maxSamples >= 0 ? Math.min(total, Math.floor(maxSamples)) : total;
  const merged = new Float32Array(limit);
  let offset = 0;
  for (let i = 0; i < chunks.length && offset < limit; i += 1) {
    const c = chunks[i];
    if (!c || c.length === 0) continue;
    const copyLen = Math.min(c.length, limit - offset);
    if (copyLen === c.length) {
      merged.set(c, offset);
    } else {
      merged.set(c.subarray(0, copyLen), offset);
    }
    offset += copyLen;
  }
  return merged;
}

/**
 * Compute 2nd-order Butterworth low-pass biquad coefficients (RBJ cookbook).
 * @param {number} cutoffHz
 * @param {number} sampleRate
 * @param {number} q
 */
function createLowPassBiquad(cutoffHz, sampleRate, q) {
  const w0 = (2 * Math.PI * cutoffHz) / sampleRate;
  const cosW0 = Math.cos(w0);
  const sinW0 = Math.sin(w0);
  const alpha = sinW0 / (2 * q);
  const a0 = 1 + alpha;
  return {
    b0: ((1 - cosW0) / 2) / a0,
    b1: (1 - cosW0) / a0,
    b2: ((1 - cosW0) / 2) / a0,
    a1: (-2 * cosW0) / a0,
    a2: (1 - alpha) / a0,
  };
}

/**
 * Apply an in-place 6th-order Butterworth low-pass filter (3 cascaded Direct Form II Transposed biquads).
 * @param {Float32Array} buffer
 * @param {number} cutoffHz
 * @param {number} sampleRate
 */
export function applyAntiAliasingFilterInPlace(buffer, cutoffHz, sampleRate) {
  if (!(buffer instanceof Float32Array) || buffer.length === 0) {
    return;
  }
  const nyquist = sampleRate * 0.5;
  if (cutoffHz <= 0 || cutoffHz >= nyquist) {
    return;
  }

  for (let s = 0; s < BUTTERWORTH_6TH_Q.length; s += 1) {
    const { b0, b1, b2, a1, a2 } = createLowPassBiquad(cutoffHz, sampleRate, BUTTERWORTH_6TH_Q[s]);
    let z1 = 0;
    let z2 = 0;
    for (let i = 0; i < buffer.length; i += 1) {
      const x = buffer[i];
      const y = b0 * x + z1;
      z1 = b1 * x - a1 * y + z2;
      z2 = b2 * x - a2 * y;
      buffer[i] = y;
    }
  }
}

/**
 * Resample a mono Float32Array from inputSampleRate to targetSampleRate (default 16000 Hz).
 * When downsampling, applies a 6th-order Butterworth anti-aliasing low-pass filter at 0.425 * targetSampleRate
 * (6800 Hz for 16 kHz output: 0 dB speech passband up to 5 kHz, -25 dB at 10 kHz, -40 dB at 12 kHz)
 * followed by linear interpolation.
 *
 * @param {Float32Array} input
 * @param {number} inputSampleRate
 * @param {number} [targetSampleRate=16000]
 * @returns {Float32Array}
 */
export function resampleMono(input, inputSampleRate, targetSampleRate = TARGET_SAMPLE_RATE) {
  if (!(input instanceof Float32Array)) {
    throw new TypeError("resampleMono expects a Float32Array.");
  }
  if (!Number.isFinite(inputSampleRate) || inputSampleRate <= 0) {
    throw new RangeError(`Invalid inputSampleRate: ${inputSampleRate}`);
  }
  if (!Number.isFinite(targetSampleRate) || targetSampleRate <= 0) {
    throw new RangeError(`Invalid targetSampleRate: ${targetSampleRate}`);
  }
  if (input.length === 0) {
    return new Float32Array(0);
  }

  // Copy & sanitize so input buffer is never mutated
  const working = new Float32Array(input.length);
  for (let i = 0; i < input.length; i += 1) {
    working[i] = sanitizeSample(input[i]);
  }

  if (Math.abs(inputSampleRate - targetSampleRate) < 1e-6) {
    return working;
  }

  if (inputSampleRate > targetSampleRate) {
    const cutoffHz = targetSampleRate * 0.425; // 6800 Hz for 16000 Hz
    applyAntiAliasingFilterInPlace(working, cutoffHz, inputSampleRate);
  }

  const ratio = inputSampleRate / targetSampleRate;
  const outputLength = Math.max(1, Math.round(working.length / ratio));
  const output = new Float32Array(outputLength);
  const lastIndex = working.length - 1;

  for (let i = 0; i < outputLength; i += 1) {
    const srcPos = i * ratio;
    const idx = Math.floor(srcPos);
    const frac = srcPos - idx;
    const s0 = working[idx <= lastIndex ? idx : lastIndex];
    const s1 = working[idx + 1 <= lastIndex ? idx + 1 : lastIndex];
    output[i] = sanitizeSample(s0 + (s1 - s0) * frac);
  }

  return output;
}

/**
 * Convert Float32 samples in [-1, 1] to signed 16-bit PCM Int16Array with clipping and NaN protection.
 * @param {Float32Array} samples
 * @returns {Int16Array}
 */
export function float32ToInt16Pcm(samples) {
  if (!(samples instanceof Float32Array)) {
    throw new TypeError("float32ToInt16Pcm expects a Float32Array.");
  }
  const pcm = new Int16Array(samples.length);
  for (let i = 0; i < samples.length; i += 1) {
    const s = sanitizeSample(samples[i]);
    pcm[i] = s < 0 ? Math.round(s * 0x8000) : Math.round(s * 0x7fff);
  }
  return pcm;
}

/**
 * Encode a signed 16-bit PCM Int16Array into a standard 44-byte RIFF/WAVE ArrayBuffer (little-endian).
 * @param {Int16Array} pcmInt16
 * @param {number} [sampleRate=16000]
 * @param {number} [channels=1]
 * @returns {ArrayBuffer}
 */
export function encodeWavPcm16(pcmInt16, sampleRate = TARGET_SAMPLE_RATE, channels = TARGET_CHANNELS) {
  if (!(pcmInt16 instanceof Int16Array)) {
    throw new TypeError("encodeWavPcm16 expects an Int16Array.");
  }
  if (!Number.isInteger(sampleRate) || sampleRate <= 0) {
    throw new RangeError(`Invalid sampleRate: ${sampleRate}`);
  }
  if (!Number.isInteger(channels) || channels <= 0) {
    throw new RangeError(`Invalid channels: ${channels}`);
  }

  const bytesPerSample = TARGET_BITS_PER_SAMPLE / 8; // 2
  const dataByteLength = pcmInt16.length * bytesPerSample;
  const totalByteLength = WAV_HEADER_BYTES + dataByteLength;
  const buffer = new ArrayBuffer(totalByteLength);
  const view = new DataView(buffer);

  // RIFF chunk descriptor
  writeAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + dataByteLength, true);
  writeAscii(view, 8, "WAVE");

  // fmt sub-chunk
  writeAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true); // PCM subchunk size
  view.setUint16(20, 1, true); // AudioFormat = 1 (PCM)
  view.setUint16(22, channels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * channels * bytesPerSample, true); // ByteRate
  view.setUint16(32, channels * bytesPerSample, true); // BlockAlign
  view.setUint16(34, TARGET_BITS_PER_SAMPLE, true);

  // data sub-chunk
  writeAscii(view, 36, "data");
  view.setUint32(40, dataByteLength, true);

  // Write PCM samples explicitly as little-endian signed 16-bit
  let offset = WAV_HEADER_BYTES;
  for (let i = 0; i < pcmInt16.length; i += 1) {
    view.setInt16(offset, pcmInt16[i], true);
    offset += 2;
  }

  return buffer;
}

function writeAscii(view, offset, str) {
  for (let i = 0; i < str.length; i += 1) {
    view.setUint8(offset + i, str.charCodeAt(i));
  }
}

/**
 * Parse and validate a standard 44-byte RIFF/WAVE PCM header.
 * @param {ArrayBuffer} arrayBuffer
 */
export function parseWavHeader(arrayBuffer) {
  if (!(arrayBuffer instanceof ArrayBuffer) || arrayBuffer.byteLength < WAV_HEADER_BYTES) {
    throw new Error("Invalid WAV buffer: too short.");
  }
  const view = new DataView(arrayBuffer);
  const readAscii = (start, len) => {
    let s = "";
    for (let i = 0; i < len; i += 1) {
      s += String.fromCharCode(view.getUint8(start + i));
    }
    return s;
  };
  return {
    riffId: readAscii(0, 4),
    riffSize: view.getUint32(4, true),
    waveId: readAscii(8, 4),
    fmtId: readAscii(12, 4),
    fmtSize: view.getUint32(16, true),
    audioFormat: view.getUint16(20, true),
    channels: view.getUint16(22, true),
    sampleRate: view.getUint32(24, true),
    byteRate: view.getUint32(28, true),
    blockAlign: view.getUint16(32, true),
    bitsPerSample: view.getUint16(34, true),
    dataId: readAscii(36, 4),
    dataSize: view.getUint32(40, true),
    totalBytes: arrayBuffer.byteLength,
  };
}

/**
 * End-to-end conversion from Float32 (mono or multichannel) at any sample rate
 * to 16 kHz mono signed 16-bit PCM WAV.
 *
 * @param {Float32Array | Array<Float32Array>} input
 * @param {number} inputSampleRate
 * @param {{ maxDurationMs?: number }} [options]
 */
export function encodeFloat32ToWav(input, inputSampleRate, options = {}) {
  const mono = downmixToMono(input);
  if (mono.length === 0) {
    throw new Error("Cannot encode empty audio.");
  }

  let boundedMono = mono;
  if (Number.isFinite(options.maxDurationMs) && options.maxDurationMs > 0) {
    const maxInputSamples = Math.floor((options.maxDurationMs / 1000) * inputSampleRate);
    if (boundedMono.length > maxInputSamples) {
      boundedMono = boundedMono.subarray(0, maxInputSamples);
    }
  }

  const resampled = resampleMono(boundedMono, inputSampleRate, TARGET_SAMPLE_RATE);
  const pcm16 = float32ToInt16Pcm(resampled);
  const wavArrayBuffer = encodeWavPcm16(pcm16, TARGET_SAMPLE_RATE, TARGET_CHANNELS);
  const durationMs = Math.round((pcm16.length / TARGET_SAMPLE_RATE) * 1000);

  return {
    wavArrayBuffer,
    sampleCount: pcm16.length,
    durationMs,
    sampleRate: TARGET_SAMPLE_RATE,
    channels: TARGET_CHANNELS,
    bitsPerSample: TARGET_BITS_PER_SAMPLE,
    sizeBytes: wavArrayBuffer.byteLength,
  };
}

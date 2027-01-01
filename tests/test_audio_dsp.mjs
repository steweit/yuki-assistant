import test from "node:test";
import assert from "node:assert/strict";

import {
  TARGET_BITS_PER_SAMPLE,
  TARGET_CHANNELS,
  TARGET_SAMPLE_RATE,
  WAV_HEADER_BYTES,
  computeRms,
  downmixToMono,
  encodeFloat32ToWav,
  encodeWavPcm16,
  float32ToInt16Pcm,
  mergeFloat32Chunks,
  parseWavHeader,
  resampleMono,
} from "../interfaces/web/chat/audio_dsp.mjs";

function generateSine(freqHz, sampleRate, durationSec, amplitude = 0.8) {
  const len = Math.round(sampleRate * durationSec);
  const out = new Float32Array(len);
  const omega = (2 * Math.PI * freqHz) / sampleRate;
  for (let i = 0; i < len; i += 1) {
    out[i] = amplitude * Math.sin(omega * i);
  }
  return out;
}

/**
 * Goertzel DFT magnitude at a specific frequency (normalized by N/2).
 */
function dftMagnitudeAt(samples, freqHz, sampleRate) {
  const n = samples.length;
  const omega = (2 * Math.PI * freqHz) / sampleRate;
  let real = 0;
  let imag = 0;
  for (let i = 0; i < n; i += 1) {
    const angle = omega * i;
    real += samples[i] * Math.cos(angle);
    imag -= samples[i] * Math.sin(angle);
  }
  return (2 / n) * Math.hypot(real, imag);
}

test("WAV header validity, sample rate, channels, bit depth, and exact 60s size", () => {
  const samples60s = new Int16Array(TARGET_SAMPLE_RATE * 60);
  const wavAb = encodeWavPcm16(samples60s, TARGET_SAMPLE_RATE, TARGET_CHANNELS);
  const hdr = parseWavHeader(wavAb);

  assert.equal(hdr.riffId, "RIFF");
  assert.equal(hdr.waveId, "WAVE");
  assert.equal(hdr.fmtId, "fmt ");
  assert.equal(hdr.fmtSize, 16);
  assert.equal(hdr.audioFormat, 1); // PCM
  assert.equal(hdr.channels, 1);
  assert.equal(hdr.sampleRate, 16000);
  assert.equal(hdr.bitsPerSample, 16);
  assert.equal(hdr.byteRate, 32000);
  assert.equal(hdr.blockAlign, 2);
  assert.equal(hdr.dataId, "data");
  assert.equal(hdr.dataSize, 1_920_000);
  assert.equal(hdr.totalBytes, 1_920_044);
  assert.equal(hdr.riffSize, hdr.totalBytes - 8);
});

test("PCM conversion and clipping with out-of-range and non-finite samples", () => {
  const input = new Float32Array([-2.5, -1.0, 0.0, 0.5, 1.0, 3.7, Number.NaN, Infinity, -Infinity]);
  const pcm = float32ToInt16Pcm(input);

  assert.equal(pcm[0], -32768);
  assert.equal(pcm[1], -32768);
  assert.equal(pcm[2], 0);
  assert.equal(pcm[3], 16384);
  assert.equal(pcm[4], 32767);
  assert.equal(pcm[5], 32767);
  assert.equal(pcm[6], 0); // NaN -> 0
  assert.equal(pcm[7], 0); // +Inf -> 0
  assert.equal(pcm[8], 0); // -Inf -> 0
});

test("Stereo to mono downmixing averages channels and sanitizes non-finite values", () => {
  const left = new Float32Array([1.0, -1.0, 0.4, Number.NaN]);
  const right = new Float32Array([0.0, -1.0, 0.6, 0.8]);
  const mono = downmixToMono([left, right]);

  assert.equal(mono.length, 4);
  assert.ok(Math.abs(mono[0] - 0.5) < 1e-6);
  assert.ok(Math.abs(mono[1] - -1.0) < 1e-6);
  assert.ok(Math.abs(mono[2] - 0.5) < 1e-6);
  assert.ok(Math.abs(mono[3] - 0.4) < 1e-6);
});

test("Resampling 48000 Hz -> 16000 Hz preserves 1000 Hz sine wave frequency and amplitude", () => {
  const src = generateSine(1000, 48000, 0.5, 0.8);
  const resampled = resampleMono(src, 48000, 16000);

  assert.equal(resampled.length, 8000);
  // Skip first 500 samples for filter transient settle
  const steady = resampled.subarray(500);
  const mag1000 = dftMagnitudeAt(steady, 1000, 16000);
  const mag500 = dftMagnitudeAt(steady, 500, 16000);
  const mag2000 = dftMagnitudeAt(steady, 2000, 16000);

  assert.ok(mag1000 > 0.75 && mag1000 < 0.85, `Expected ~0.8 at 1000 Hz, got ${mag1000}`);
  assert.ok(mag500 < 0.02, `Unexpected energy at 500 Hz: ${mag500}`);
  assert.ok(mag2000 < 0.02, `Unexpected energy at 2000 Hz: ${mag2000}`);
});

test("Resampling 44100 Hz -> 16000 Hz preserves 440 Hz sine wave", () => {
  const src = generateSine(440, 44100, 0.5, 0.75);
  const resampled = resampleMono(src, 44100, 16000);

  assert.ok(Math.abs(resampled.length - 8000) <= 2);
  const steady = resampled.subarray(500);
  const mag440 = dftMagnitudeAt(steady, 440, 16000);
  assert.ok(mag440 > 0.70 && mag440 < 0.80, `Expected ~0.75 at 440 Hz, got ${mag440}`);
});

test("Anti-aliasing attenuates frequencies above 8 kHz Nyquist before 16 kHz decimation", () => {
  // 12 kHz sine at 48 kHz would alias to 4 kHz without low-pass filtering
  const highFreq = generateSine(12000, 48000, 0.5, 0.9);
  const resampled = resampleMono(highFreq, 48000, 16000);
  const steady = resampled.subarray(500);
  const aliasedRms = computeRms(steady);
  const inputRms = computeRms(highFreq);

  // Expect > 30 dB attenuation (ratio < 0.0316)
  const ratio = aliasedRms / inputRms;
  assert.ok(ratio < 0.03, `Expected strong anti-aliasing attenuation (<0.03), got ratio=${ratio}`);
});

test("Empty audio and invalid inputs are rejected cleanly", () => {
  assert.throws(() => encodeFloat32ToWav(new Float32Array(0), 48000), /empty audio/i);
  assert.throws(() => resampleMono(new Float32Array(10), 0, 16000), RangeError);
  assert.throws(() => resampleMono(new Float32Array(10), 48000, -1), RangeError);
  assert.throws(() => downmixToMono([]), TypeError);
});

test("Duration truncation and chunk memory bounding work as expected", () => {
  const chunks = [new Float32Array(1000), new Float32Array(1000), new Float32Array(1000)];
  const merged = mergeFloat32Chunks(chunks, 2500);
  assert.equal(merged.length, 2500);

  const twoSec = generateSine(440, 48000, 2.0, 0.5);
  const encoded = encodeFloat32ToWav(twoSec, 48000, { maxDurationMs: 1000 });
  assert.equal(encoded.sampleRate, TARGET_SAMPLE_RATE);
  assert.equal(encoded.channels, TARGET_CHANNELS);
  assert.equal(encoded.bitsPerSample, TARGET_BITS_PER_SAMPLE);
  assert.equal(encoded.sampleCount, 16000);
  assert.equal(encoded.sizeBytes, WAV_HEADER_BYTES + 16000 * 2);
});

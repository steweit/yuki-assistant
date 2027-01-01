import test from "node:test";
import assert from "node:assert/strict";

import {
  BrowserAudioRecorder,
  RECORDER_ERROR_CODES,
  RECORDER_STATES,
} from "../interfaces/web/chat/browser_audio_recorder.mjs";
import { parseWavHeader } from "../interfaces/web/chat/audio_dsp.mjs";

function createMockEnvironment({ sampleRate = 48000, getUserMediaImpl = null, secureContext = true } = {}) {
  const stoppedTracks = [];
  const closedContexts = [];
  const disconnectedNodes = [];

  class MockTrack {
    constructor() {
      this.stopped = false;
      this.listeners = new Map();
    }
    stop() {
      this.stopped = true;
      stoppedTracks.push(this);
    }
    addEventListener(type, fn) {
      if (!this.listeners.has(type)) this.listeners.set(type, new Set());
      this.listeners.get(type).add(fn);
    }
    removeEventListener(type, fn) {
      if (this.listeners.has(type)) this.listeners.get(type).delete(fn);
    }
    emitEnded() {
      for (const fn of this.listeners.get("ended") || []) fn();
    }
  }

  class MockStream {
    constructor() {
      this.tracks = [new MockTrack()];
    }
    getTracks() {
      return this.tracks;
    }
    getAudioTracks() {
      return this.tracks;
    }
  }

  let latestWorkletNode = null;

  class MockAudioWorkletNode {
    constructor() {
      this.disconnected = false;
      this.port = {
        onmessage: null,
        postMessage: (msg) => {
          if (msg && msg.type === "stop" && typeof this.port.onmessage === "function") {
            this.port.onmessage({ data: { type: "flushed" } });
          }
        },
      };
      latestWorkletNode = this;
    }
    connect() {}
    disconnect() {
      this.disconnected = true;
      disconnectedNodes.push(this);
    }
    pushChunk(samples, rms = 0.25) {
      if (typeof this.port.onmessage === "function") {
        this.port.onmessage({ data: { type: "chunk", samples, rms } });
      }
    }
  }

  class MockAudioContext {
    constructor() {
      this.sampleRate = sampleRate;
      this.state = "suspended";
      this.destination = {};
      this.audioWorklet = {
        addModule: async () => {},
      };
    }
    async resume() {
      this.state = "running";
    }
    createMediaStreamSource() {
      return {
        connect() {},
        disconnect() {
          disconnectedNodes.push("source");
        },
      };
    }
    createGain() {
      return {
        gain: { value: 1 },
        connect() {},
        disconnect() {
          disconnectedNodes.push("gain");
        },
      };
    }
    async close() {
      this.state = "closed";
      closedContexts.push(this);
    }
  }
  MockAudioContext.prototype.audioWorklet = {};

  const createdStreams = [];
  const deps = {
    window: {
      isSecureContext: secureContext,
      addEventListener() {},
      removeEventListener() {},
    },
    document: {
      hidden: false,
      addEventListener() {},
      removeEventListener() {},
    },
    navigator: {
      mediaDevices: {
        getUserMedia:
          getUserMediaImpl ||
          (async () => {
            const s = new MockStream();
            createdStreams.push(s);
            return s;
          }),
      },
    },
    AudioContext: MockAudioContext,
    AudioWorkletNode: MockAudioWorkletNode,
    Blob: globalThis.Blob,
  };

  return {
    deps,
    MockStream,
    createdStreams,
    stoppedTracks,
    closedContexts,
    disconnectedNodes,
    getLatestWorkletNode: () => latestWorkletNode,
  };
}

test("Full lifecycle: start -> record -> stop produces valid 16 kHz mono WAV and releases all resources", async () => {
  const env = createMockEnvironment({ sampleRate: 48000 });
  const states = [];
  const recorder = new BrowserAudioRecorder({
    minDurationMs: 100,
    onStateChange: (s) => states.push(s),
    _deps: env.deps,
  });

  assert.equal(recorder.isSupported(), true);
  assert.equal(recorder.getState(), RECORDER_STATES.IDLE);

  await recorder.start();
  assert.equal(recorder.getState(), RECORDER_STATES.RECORDING);

  // Push 0.5 seconds of 48 kHz mono audio
  const chunk = new Float32Array(24000);
  for (let i = 0; i < chunk.length; i += 1) {
    chunk[i] = 0.5 * Math.sin((2 * Math.PI * 440 * i) / 48000);
  }
  env.getLatestWorkletNode().pushChunk(chunk, 0.35);

  const result = await recorder.stop();
  assert.ok(result);
  assert.equal(recorder.getState(), RECORDER_STATES.IDLE);
  assert.equal(result.sampleRate, 16000);
  assert.equal(result.channels, 1);
  assert.equal(result.bitsPerSample, 16);
  assert.equal(result.durationMs, 500);
  assert.equal(result.sizeBytes, 44 + 8000 * 2);

  const hdr = parseWavHeader(result.wavArrayBuffer);
  assert.equal(hdr.sampleRate, 16000);
  assert.equal(hdr.channels, 1);

  // Verify complete resource cleanup
  assert.equal(env.stoppedTracks.length, 1);
  assert.equal(env.closedContexts.length, 1);
  assert.ok(env.disconnectedNodes.length >= 2);
  assert.deepEqual(states, [
    RECORDER_STATES.REQUESTING_PERMISSION,
    RECORDER_STATES.RECORDING,
    RECORDER_STATES.STOPPING,
    RECORDER_STATES.PROCESSING,
    RECORDER_STATES.IDLE,
  ]);
});

test("Double-click start() is rejected cleanly without leaking streams", async () => {
  const env = createMockEnvironment();
  const recorder = new BrowserAudioRecorder({ _deps: env.deps });

  await recorder.start();
  await assert.rejects(
    () => recorder.start(),
    (err) => err.code === RECORDER_ERROR_CODES.INVALID_STATE
  );
  await recorder.cancel();
  assert.equal(env.stoppedTracks.length, 1);
  assert.equal(recorder.getState(), RECORDER_STATES.IDLE);
});

test("Late getUserMedia resolution after cancel() immediately stops leaked tracks", async () => {
  let resolveGum;
  let lateStream;
  const env = createMockEnvironment({
    getUserMediaImpl: () =>
      new Promise((resolve) => {
        resolveGum = resolve;
      }),
  });

  const recorder = new BrowserAudioRecorder({ _deps: env.deps });
  const startPromise = recorder.start();
  assert.equal(recorder.getState(), RECORDER_STATES.REQUESTING_PERMISSION);

  // User clicks Cancel while browser permission dialog is still open
  await recorder.cancel();
  assert.equal(recorder.getState(), RECORDER_STATES.IDLE);

  // Browser later resolves getUserMedia with a live stream
  lateStream = new env.MockStream();
  resolveGum(lateStream);
  await startPromise;

  assert.equal(lateStream.tracks[0].stopped, true, "Late-resolved track must be stopped immediately");
  assert.equal(recorder.getState(), RECORDER_STATES.IDLE);
});

test("Permission denied transitions to error state and does not leak resources", async () => {
  const env = createMockEnvironment({
    getUserMediaImpl: async () => {
      const err = new Error("Permission dismissed");
      err.name = "NotAllowedError";
      throw err;
    },
  });

  let capturedError = null;
  const recorder = new BrowserAudioRecorder({
    onError: (e) => {
      capturedError = e;
    },
    _deps: env.deps,
  });

  await assert.rejects(
    () => recorder.start(),
    (err) => err.code === RECORDER_ERROR_CODES.PERMISSION_DENIED
  );
  assert.equal(recorder.getState(), RECORDER_STATES.ERROR);
  assert.equal(capturedError.code, RECORDER_ERROR_CODES.PERMISSION_DENIED);
});

test("Microphone disconnect during recording emits DEVICE_DISCONNECTED and cleans up", async () => {
  const env = createMockEnvironment();
  let capturedError = null;
  const recorder = new BrowserAudioRecorder({
    onError: (e) => {
      capturedError = e;
    },
    _deps: env.deps,
  });

  await recorder.start();
  env.createdStreams[0].tracks[0].emitEnded();

  assert.equal(recorder.getState(), RECORDER_STATES.ERROR);
  assert.equal(capturedError.code, RECORDER_ERROR_CODES.DEVICE_DISCONNECTED);
});

test("Memory limit exceeded aborts recording safely", async () => {
  const env = createMockEnvironment({ sampleRate: 48000 });
  let capturedError = null;
  const recorder = new BrowserAudioRecorder({
    maxMemoryBytes: 65536, // 64 KiB
    onError: (e) => {
      capturedError = e;
    },
    _deps: env.deps,
  });

  await recorder.start();
  // Push 20000 Float32 samples = 80000 bytes > 65536 bytes
  env.getLatestWorkletNode().pushChunk(new Float32Array(20000), 0.2);

  assert.equal(recorder.getState(), RECORDER_STATES.ERROR);
  assert.equal(capturedError.code, RECORDER_ERROR_CODES.MEMORY_LIMIT_EXCEEDED);
});

test("Insecure context is rejected before calling getUserMedia", async () => {
  let gumCalled = false;
  const env = createMockEnvironment({
    secureContext: false,
    getUserMediaImpl: async () => {
      gumCalled = true;
      return new env.MockStream();
    },
  });

  const recorder = new BrowserAudioRecorder({ _deps: env.deps });
  assert.equal(recorder.isSupported(), false);
  await assert.rejects(
    () => recorder.start(),
    (err) => err.code === RECORDER_ERROR_CODES.INSECURE_CONTEXT
  );
  assert.equal(gumCalled, false);
});

test("dispose() permanently shuts down recorder", async () => {
  const env = createMockEnvironment();
  const recorder = new BrowserAudioRecorder({ _deps: env.deps });
  await recorder.start();
  await recorder.dispose();
  assert.equal(recorder.getState(), RECORDER_STATES.DISPOSED);
  assert.equal(env.stoppedTracks.length, 1);
  assert.equal(env.closedContexts.length, 1);

  await assert.rejects(
    () => recorder.start(),
    (err) => err.code === RECORDER_ERROR_CODES.DISPOSED
  );
});

test("permission timeout stops a stream returned after the timeout", async () => {
  let resolve;
  const env = createMockEnvironment({getUserMediaImpl:()=>new Promise(r=>resolve=r)});
  const recorder = new BrowserAudioRecorder({_deps:env.deps,permissionTimeoutMs:10});
  await assert.rejects(recorder.start(), e=>e.code===RECORDER_ERROR_CODES.PERMISSION_TIMEOUT);
  const stream=new env.MockStream();
  resolve(stream);
  await new Promise(r=>setImmediate(r));
  assert.equal(stream.getTracks()[0].stopped,true);
  await recorder.dispose();
});

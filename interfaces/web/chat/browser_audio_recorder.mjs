/**
 * Yukikoe 0.7.5 — Browser Audio Recorder Engine 0.1
 * Lightweight, privacy-first, CSP-safe browser audio recorder.
 *
 * Primary capture: Web Audio API + AudioWorklet (no ScriptProcessorNode).
 * Fallback capture: MediaRecorder + AudioContext.decodeAudioData (only if AudioWorklet is unavailable).
 * Output: WAV PCM mono, 16000 Hz, signed 16-bit little-endian (Blob + ArrayBuffer).
 */

import {
  DEFAULT_MAX_DURATION_MS,
  DEFAULT_MAX_MEMORY_BYTES,
  MAX_ALLOWED_DURATION_MS,
  MIN_DURATION_MS,
  TARGET_BITS_PER_SAMPLE,
  TARGET_CHANNELS,
  TARGET_SAMPLE_RATE,
  downmixToMono,
  encodeFloat32ToWav,
  mergeFloat32Chunks,
} from "./audio_dsp.mjs";

export const RECORDER_STATES = Object.freeze({
  IDLE: "idle",
  REQUESTING_PERMISSION: "requesting_permission",
  RECORDING: "recording",
  STOPPING: "stopping",
  PROCESSING: "processing",
  ERROR: "error",
  DISPOSED: "disposed",
});

export const RECORDER_ERROR_CODES = Object.freeze({
  INSECURE_CONTEXT: "INSECURE_CONTEXT",
  UNSUPPORTED_BROWSER: "UNSUPPORTED_BROWSER",
  PERMISSION_DENIED: "PERMISSION_DENIED",
  PERMISSION_TIMEOUT: "PERMISSION_TIMEOUT",
  DEVICE_NOT_FOUND: "DEVICE_NOT_FOUND",
  DEVICE_BUSY: "DEVICE_BUSY",
  DEVICE_DISCONNECTED: "DEVICE_DISCONNECTED",
  AUDIO_CONTEXT_ERROR: "AUDIO_CONTEXT_ERROR",
  WORKLET_LOAD_ERROR: "WORKLET_LOAD_ERROR",
  INVALID_STATE: "INVALID_STATE",
  TOO_SHORT: "TOO_SHORT",
  EMPTY_AUDIO: "EMPTY_AUDIO",
  MEMORY_LIMIT_EXCEEDED: "MEMORY_LIMIT_EXCEEDED",
  CANCELLED: "CANCELLED",
  PROCESSING_ERROR: "PROCESSING_ERROR",
  DISPOSED: "DISPOSED",
});

export class BrowserAudioRecorderError extends Error {
  /**
   * @param {string} code
   * @param {string} message
   * @param {unknown} [cause]
   */
  constructor(code, message, cause = undefined) {
    super(message);
    this.name = "BrowserAudioRecorderError";
    this.code = code;
    if (cause !== undefined) {
      this.cause = cause;
    }
  }
}

function nowMs() {
  if (typeof performance !== "undefined" && typeof performance.now === "function") {
    return performance.now();
  }
  return Date.now();
}

function resolveDefaultWorkletUrl() {
  try {
    return new URL("./audio_worklet.js", import.meta.url).href;
  } catch {
    return "./audio_worklet.js";
  }
}

function mapMediaDeviceError(err) {
  const name = err && typeof err === "object" ? String(err.name || "") : "";
  if (name === "NotAllowedError" || name === "PermissionDeniedError" || name === "SecurityError") {
    return new BrowserAudioRecorderError(
      RECORDER_ERROR_CODES.PERMISSION_DENIED,
      "Accesso al microfono negato. Verifica i permessi del browser e che la pagina sia servita in HTTPS o localhost.",
      err
    );
  }
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return new BrowserAudioRecorderError(
      RECORDER_ERROR_CODES.DEVICE_NOT_FOUND,
      "Nessun microfono rilevato sul dispositivo.",
      err
    );
  }
  if (name === "NotReadableError" || name === "TrackStartError" || name === "AbortError") {
    return new BrowserAudioRecorderError(
      RECORDER_ERROR_CODES.DEVICE_BUSY,
      "Il microfono è occupato da un'altra applicazione o non è accessibile.",
      err
    );
  }
  return new BrowserAudioRecorderError(
    RECORDER_ERROR_CODES.AUDIO_CONTEXT_ERROR,
    `Errore durante l'accesso al microfono: ${err && err.message ? err.message : String(err)}`,
    err
  );
}

/**
 * BrowserAudioRecorder — EventTarget + callback API.
 * Events emitted: "statechange", "duration", "level", "error", "maxduration".
 */
export class BrowserAudioRecorder extends EventTarget {
  /**
   * @param {object} [options]
   * @param {number} [options.maxDurationMs=60000]
   * @param {number} [options.minDurationMs=300]
   * @param {number} [options.maxMemoryBytes=25165824]
   * @param {number} [options.permissionTimeoutMs=30000]
   * @param {string} [options.workletUrl]
   * @param {boolean} [options.stopOnHidden=true]
   * @param {function} [options.onStateChange]
   * @param {function} [options.onDuration]
   * @param {function} [options.onLevel]
   * @param {function} [options.onError]
   * @param {function} [options.onMaxDuration]
   * @param {object} [options._deps] Dependency injection for automated tests
   */
  constructor(options = {}) {
    super();

    const maxDurationMs =
      options.maxDurationMs !== undefined ? Number(options.maxDurationMs) : DEFAULT_MAX_DURATION_MS;
    const minDurationMs =
      options.minDurationMs !== undefined ? Number(options.minDurationMs) : MIN_DURATION_MS;
    const maxMemoryBytes =
      options.maxMemoryBytes !== undefined ? Number(options.maxMemoryBytes) : DEFAULT_MAX_MEMORY_BYTES;
    const permissionTimeoutMs =
      options.permissionTimeoutMs !== undefined ? Number(options.permissionTimeoutMs) : 30_000;

    if (!Number.isFinite(maxDurationMs) || maxDurationMs < MIN_DURATION_MS || maxDurationMs > MAX_ALLOWED_DURATION_MS) {
      throw new RangeError(
        `maxDurationMs must be between ${MIN_DURATION_MS} and ${MAX_ALLOWED_DURATION_MS} ms.`
      );
    }
    if (!Number.isFinite(minDurationMs) || minDurationMs < 0 || minDurationMs > maxDurationMs) {
      throw new RangeError(`minDurationMs must be between 0 and maxDurationMs (${maxDurationMs}).`);
    }
    if (!Number.isFinite(maxMemoryBytes) || maxMemoryBytes < 65536) {
      throw new RangeError("maxMemoryBytes must be at least 65536 bytes.");
    }

    this._config = {
      maxDurationMs,
      minDurationMs,
      maxMemoryBytes,
      permissionTimeoutMs,
      workletUrl: options.workletUrl || resolveDefaultWorkletUrl(),
      stopOnHidden: options.stopOnHidden !== false,
      workletOnly: options.workletOnly === true,
    };

    this._callbacks = {
      onStateChange: typeof options.onStateChange === "function" ? options.onStateChange : null,
      onDuration: typeof options.onDuration === "function" ? options.onDuration : null,
      onLevel: typeof options.onLevel === "function" ? options.onLevel : null,
      onError: typeof options.onError === "function" ? options.onError : null,
      onMaxDuration: typeof options.onMaxDuration === "function" ? options.onMaxDuration : null,
    };

    const g = typeof globalThis !== "undefined" ? globalThis : {};
    this._deps = {
      navigator: (options._deps && options._deps.navigator) || g.navigator || null,
      window: (options._deps && options._deps.window) || g.window || null,
      document: (options._deps && options._deps.document) || g.document || null,
      AudioContext:
        (options._deps && options._deps.AudioContext) ||
        g.AudioContext ||
        g.webkitAudioContext ||
        null,
      AudioWorkletNode:
        (options._deps && options._deps.AudioWorkletNode) || g.AudioWorkletNode || null,
      MediaRecorder: (options._deps && options._deps.MediaRecorder) || g.MediaRecorder || null,
      Blob: (options._deps && options._deps.Blob) || g.Blob || null,
    };

    this._state = RECORDER_STATES.IDLE;
    this._sessionId = 0;

    // Active recording resources
    this._stream = null;
    this._audioContext = null;
    this._sourceNode = null;
    this._workletNode = null;
    this._silentGainNode = null;
    this._mediaRecorder = null;
    this._mediaChunks = [];
    this._pcmChunks = [];
    this._capturedBytes = 0;
    this._capturedSamples = 0;
    this._inputSampleRate = TARGET_SAMPLE_RATE;
    this._recordStartMs = 0;
    this._captureMode = "worklet"; // "worklet" | "mediarecorder"

    // Timers & lifecycle listeners
    this._durationTimer = null;
    this._maxDurationTimer = null;
    this._permissionTimer = null;
    this._trackEndedHandlers = [];
    this._boundPageHide = () => this._handlePageHide();
    this._boundVisibilityChange = () => this._handleVisibilityChange();
    this._lifecycleAttached = false;
  }

  /**
   * Static check for browser/environment support.
   * @param {object} [deps]
   * @returns {{ supported: boolean, secureContext: boolean, hasGetUserMedia: boolean, hasAudioContext: boolean, hasAudioWorklet: boolean, hasMediaRecorder: boolean, reason: string | null }}
   */
  static checkSupport(deps = {}) {
    const g = typeof globalThis !== "undefined" ? globalThis : {};
    const win = deps.window || g.window || null;
    const nav = deps.navigator || g.navigator || null;
    const AudioCtx = deps.AudioContext || g.AudioContext || g.webkitAudioContext || null;
    const WorkletNode = deps.AudioWorkletNode || g.AudioWorkletNode || null;
    const MediaRec = deps.MediaRecorder || g.MediaRecorder || null;

    const secureContext = win ? win.isSecureContext !== false : true;
    const hasGetUserMedia = Boolean(nav && nav.mediaDevices && typeof nav.mediaDevices.getUserMedia === "function");
    const hasAudioContext = typeof AudioCtx === "function";
    const hasAudioWorklet = Boolean(
      hasAudioContext && AudioCtx.prototype && "audioWorklet" in AudioCtx.prototype && typeof WorkletNode === "function"
    );
    const hasMediaRecorder = typeof MediaRec === "function";

    let reason = null;
    if (!secureContext) {
      reason = "Contesto non sicuro: getUserMedia richiede HTTPS (con certificato attendibile) o localhost.";
    } else if (!hasGetUserMedia) {
      reason = "navigator.mediaDevices.getUserMedia non disponibile in questo browser.";
    } else if (!hasAudioContext) {
      reason = "Web Audio API (AudioContext) non disponibile in questo browser.";
    } else if (!hasAudioWorklet && !hasMediaRecorder) {
      reason = "Né AudioWorklet né MediaRecorder sono disponibili in questo browser.";
    }

    return {
      supported: reason === null,
      secureContext,
      hasGetUserMedia,
      hasAudioContext,
      hasAudioWorklet,
      hasMediaRecorder,
      reason,
    };
  }

  isSupported() {
    return BrowserAudioRecorder.checkSupport(this._deps).supported;
  }

  getState() {
    return this._state;
  }

  _setState(nextState) {
    if (this._state === nextState) return;
    const previousState = this._state;
    this._state = nextState;
    const detail = { state: nextState, previousState };
    if (this._callbacks.onStateChange) {
      try {
        this._callbacks.onStateChange(nextState, previousState);
      } catch {
        // Isolate user callback errors
      }
    }
    this.dispatchEvent(new CustomEvent("statechange", { detail }));
  }

  _emit(type, callbackKey, detail) {
    const cb = this._callbacks[callbackKey];
    if (cb) {
      try {
        cb(detail);
      } catch {
        // Isolate user callback errors
      }
    }
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }

  _fail(error) {
    const recErr =
      error instanceof BrowserAudioRecorderError
        ? error
        : new BrowserAudioRecorderError(
            RECORDER_ERROR_CODES.PROCESSING_ERROR,
            error && error.message ? error.message : String(error),
            error
          );
    if (this._state !== RECORDER_STATES.DISPOSED) {
      this._setState(RECORDER_STATES.ERROR);
    }
    this._emit("error", "onError", recErr);
    return recErr;
  }

  _attachLifecycleListeners() {
    if (this._lifecycleAttached) return;
    const win = this._deps.window;
    const doc = this._deps.document;
    if (win && typeof win.addEventListener === "function") {
      win.addEventListener("pagehide", this._boundPageHide);
      win.addEventListener("beforeunload", this._boundPageHide);
    }
    if (doc && typeof doc.addEventListener === "function") {
      doc.addEventListener("visibilitychange", this._boundVisibilityChange);
    }
    this._lifecycleAttached = true;
  }

  _detachLifecycleListeners() {
    if (!this._lifecycleAttached) return;
    const win = this._deps.window;
    const doc = this._deps.document;
    if (win && typeof win.removeEventListener === "function") {
      win.removeEventListener("pagehide", this._boundPageHide);
      win.removeEventListener("beforeunload", this._boundPageHide);
    }
    if (doc && typeof doc.removeEventListener === "function") {
      doc.removeEventListener("visibilitychange", this._boundVisibilityChange);
    }
    this._lifecycleAttached = false;
  }

  _handlePageHide() {
    if (
      this._state === RECORDER_STATES.REQUESTING_PERMISSION ||
      this._state === RECORDER_STATES.RECORDING ||
      this._state === RECORDER_STATES.STOPPING ||
      this._state === RECORDER_STATES.PROCESSING
    ) {
      this.cancel();
    }
  }

  _handleVisibilityChange() {
    const doc = this._deps.document;
    if (!this._config.stopOnHidden || !doc || !doc.hidden) return;
    if (this._state === RECORDER_STATES.RECORDING || this._state === RECORDER_STATES.REQUESTING_PERMISSION) {
      this.cancel();
    }
  }

  _clearTimers() {
    if (this._durationTimer !== null) {
      clearInterval(this._durationTimer);
      this._durationTimer = null;
    }
    if (this._maxDurationTimer !== null) {
      clearTimeout(this._maxDurationTimer);
      this._maxDurationTimer = null;
    }
    if (this._permissionTimer !== null) {
      clearTimeout(this._permissionTimer);
      this._permissionTimer = null;
    }
  }

  _stopStreamTracks(stream) {
    if (!stream || typeof stream.getTracks !== "function") return;
    const tracks = stream.getTracks();
    for (let i = 0; i < tracks.length; i += 1) {
      try {
        tracks[i].stop();
      } catch {
        // Ignore already-stopped tracks
      }
    }
  }

  async _cleanupAudioResources({ keepBuffers = false } = {}) {
    this._clearTimers();
    this._detachLifecycleListeners();

    for (let i = 0; i < this._trackEndedHandlers.length; i += 1) {
      const { track, handler } = this._trackEndedHandlers[i];
      if (track && typeof track.removeEventListener === "function") {
        try {
          track.removeEventListener("ended", handler);
        } catch {
          // Ignore
        }
      }
    }
    this._trackEndedHandlers = [];

    if (this._workletNode) {
      try {
        if (this._workletNode.port) {
          this._workletNode.port.onmessage = null;
        }
        this._workletNode.disconnect();
      } catch {
        // Ignore
      }
      this._workletNode = null;
    }

    if (this._sourceNode) {
      try {
        this._sourceNode.disconnect();
      } catch {
        // Ignore
      }
      this._sourceNode = null;
    }

    if (this._silentGainNode) {
      try {
        this._silentGainNode.disconnect();
      } catch {
        // Ignore
      }
      this._silentGainNode = null;
    }

    if (this._mediaRecorder) {
      try {
        if (this._mediaRecorder.state !== "inactive") {
          this._mediaRecorder.stop();
        }
      } catch {
        // Ignore
      }
      this._mediaRecorder = null;
    }

    if (this._stream) {
      this._stopStreamTracks(this._stream);
      this._stream = null;
    }

    if (this._audioContext) {
      const ctx = this._audioContext;
      this._audioContext = null;
      if (typeof ctx.close === "function" && ctx.state !== "closed") {
        try {
          await ctx.close();
        } catch {
          // Ignore close errors
        }
      }
    }

    if (!keepBuffers) {
      this._pcmChunks = [];
      this._mediaChunks = [];
      this._capturedBytes = 0;
      this._capturedSamples = 0;
    }
  }

  /**
   * Request microphone permission (on explicit user action) and start recording.
   * @returns {Promise<void>}
   */
  async start() {
    if (this._state === RECORDER_STATES.DISPOSED) {
      throw this._fail(
        new BrowserAudioRecorderError(RECORDER_ERROR_CODES.DISPOSED, "Il registratore è stato dismesso (disposed).")
      );
    }

    // Prevent double-click / re-entrant start
    if (this._state !== RECORDER_STATES.IDLE && this._state !== RECORDER_STATES.ERROR) {
      throw new BrowserAudioRecorderError(
        RECORDER_ERROR_CODES.INVALID_STATE,
        `Impossibile avviare la registrazione nello stato '${this._state}'.`
      );
    }

    const support = BrowserAudioRecorder.checkSupport(this._deps);
    if (!support.supported) {
      const code = !support.secureContext
        ? RECORDER_ERROR_CODES.INSECURE_CONTEXT
        : RECORDER_ERROR_CODES.UNSUPPORTED_BROWSER;
      throw this._fail(new BrowserAudioRecorderError(code, support.reason));
    }

    const sessionId = ++this._sessionId;
    this._pcmChunks = [];
    this._mediaChunks = [];
    this._capturedBytes = 0;
    this._capturedSamples = 0;
    this._setState(RECORDER_STATES.REQUESTING_PERMISSION);
    this._attachLifecycleListeners();

    let stream;
    try {
      const constraints = {
        audio: {
          channelCount: { ideal: 1 },
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
        video: false,
      };

      let permissionExpired = false;
      const gumPromise = this._deps.navigator.mediaDevices.getUserMedia(constraints);
      // A browser permission prompt cannot be aborted; release a late stream
      // even if Promise.race has already rejected on timeout.
      gumPromise.then((lateStream) => {
        if (permissionExpired) this._stopStreamTracks(lateStream);
      }, () => {});
      const timeoutPromise = new Promise((_, reject) => {
        this._permissionTimer = setTimeout(() => {
          permissionExpired = true;
          reject(
            new BrowserAudioRecorderError(
              RECORDER_ERROR_CODES.PERMISSION_TIMEOUT,
              "Richiesta di accesso al microfono scaduta: nessuna risposta dall'utente."
            )
          );
        }, this._config.permissionTimeoutMs);
      });

      stream = await Promise.race([gumPromise, timeoutPromise]);
      if (this._permissionTimer !== null) {
        clearTimeout(this._permissionTimer);
        this._permissionTimer = null;
      }

      // Guard against late resolution after cancel(), stop(), or dispose()
      if (sessionId !== this._sessionId || this._state !== RECORDER_STATES.REQUESTING_PERMISSION) {
        this._stopStreamTracks(stream);
        return;
      }
    } catch (err) {
      if (this._permissionTimer !== null) {
        clearTimeout(this._permissionTimer);
        this._permissionTimer = null;
      }
      // If cancelled/disposed while awaiting permission, do not overwrite state with error
      if (sessionId !== this._sessionId || this._state === RECORDER_STATES.IDLE || this._state === RECORDER_STATES.DISPOSED) {
        return;
      }
      await this._cleanupAudioResources();
      const mapped = err instanceof BrowserAudioRecorderError ? err : mapMediaDeviceError(err);
      throw this._fail(mapped);
    }

    this._stream = stream;
    const audioTracks = typeof stream.getAudioTracks === "function" ? stream.getAudioTracks() : stream.getTracks();
    for (let i = 0; i < audioTracks.length; i += 1) {
      const track = audioTracks[i];
      if (track && typeof track.addEventListener === "function") {
        const handler = () => {
          if (sessionId === this._sessionId && this._state === RECORDER_STATES.RECORDING) {
            this._cleanupAudioResources().catch(() => {});
            this._fail(
              new BrowserAudioRecorderError(
                RECORDER_ERROR_CODES.DEVICE_DISCONNECTED,
                "Il microfono è stato scollegato durante la registrazione."
              )
            );
          }
        };
        track.addEventListener("ended", handler);
        this._trackEndedHandlers.push({ track, handler });
      }
    }

    try {
      const AudioCtx = this._deps.AudioContext;
      const ctx = new AudioCtx();
      this._audioContext = ctx;
      this._inputSampleRate = Number.isFinite(ctx.sampleRate) && ctx.sampleRate > 0 ? ctx.sampleRate : 48000;

      if (ctx.state === "suspended" && typeof ctx.resume === "function") {
        await ctx.resume();
      }

      // Check cancellation after async resume
      if (sessionId !== this._sessionId) {
        await this._cleanupAudioResources();
        return;
      }

      const canUseWorklet = Boolean(
        ctx.audioWorklet &&
          typeof ctx.audioWorklet.addModule === "function" &&
          typeof this._deps.AudioWorkletNode === "function"
      );

      if (canUseWorklet) {
        await this._initWorkletCapture(ctx, stream, sessionId);
      } else if (!this._config.workletOnly && typeof this._deps.MediaRecorder === "function") {
        this._initMediaRecorderFallback(stream, sessionId);
      } else {
        throw new BrowserAudioRecorderError(
          RECORDER_ERROR_CODES.UNSUPPORTED_BROWSER,
          "AudioWorklet non supportato e nessun fallback disponibile."
        );
      }

      if (sessionId !== this._sessionId) {
        await this._cleanupAudioResources();
        return;
      }

      this._recordStartMs = nowMs();
      this._setState(RECORDER_STATES.RECORDING);

      // Duration ticker (100 ms interval — UI feedback only, no audio polling)
      this._durationTimer = setInterval(() => {
        if (sessionId !== this._sessionId || this._state !== RECORDER_STATES.RECORDING) return;
        const elapsedMs = Math.max(0, Math.round(nowMs() - this._recordStartMs));
        this._emit("duration", "onDuration", { durationMs: elapsedMs, maxDurationMs: this._config.maxDurationMs });
      }, 100);

      // Hard max duration guard
      this._maxDurationTimer = setTimeout(() => {
        if (sessionId !== this._sessionId || this._state !== RECORDER_STATES.RECORDING) return;
        this._emit("maxduration", "onMaxDuration", { maxDurationMs: this._config.maxDurationMs });
        if (sessionId === this._sessionId && this._state === RECORDER_STATES.RECORDING) this.stop().catch(() => {});
      }, this._config.maxDurationMs);
    } catch (err) {
      await this._cleanupAudioResources();
      if (sessionId !== this._sessionId || this._state === RECORDER_STATES.DISPOSED) {
        return;
      }
      const wrapped =
        err instanceof BrowserAudioRecorderError
          ? err
          : new BrowserAudioRecorderError(
              RECORDER_ERROR_CODES.AUDIO_CONTEXT_ERROR,
              `Errore di inizializzazione audio: ${err && err.message ? err.message : String(err)}`,
              err
            );
      throw this._fail(wrapped);
    }
  }

  async _initWorkletCapture(ctx, stream, sessionId) {
    this._captureMode = "worklet";
    try {
      await ctx.audioWorklet.addModule(this._config.workletUrl);
    } catch (err) {
      throw new BrowserAudioRecorderError(
        RECORDER_ERROR_CODES.WORKLET_LOAD_ERROR,
        `Impossibile caricare AudioWorklet (${this._config.workletUrl}). Verifica percorsi e Content-Security-Policy.`,
        err
      );
    }

    if (sessionId !== this._sessionId) return;

    const source = ctx.createMediaStreamSource(stream);
    const WorkletNodeCtor = this._deps.AudioWorkletNode;
    const workletNode = new WorkletNodeCtor(ctx, "yukikoe-capture-processor", {
      numberOfInputs: 1,
      numberOfOutputs: 1,
      channelCount: 1,
      processorOptions: { chunkSize: 4096 },
    });

    // Connect through a zero-gain node to destination so Chrome/Safari keep the audio graph pulling
    const silentGain = ctx.createGain();
    silentGain.gain.value = 0;

    source.connect(workletNode);
    workletNode.connect(silentGain);
    silentGain.connect(ctx.destination);

    this._sourceNode = source;
    this._workletNode = workletNode;
    this._silentGainNode = silentGain;

    workletNode.port.onmessage = (event) => {
      if (sessionId !== this._sessionId) return;
      const msg = event && event.data;
      if (!msg || msg.type !== "chunk" || !(msg.samples instanceof Float32Array)) return;

      const chunkBytes = msg.samples.byteLength;
      if (this._capturedBytes + chunkBytes > this._config.maxMemoryBytes) {
        this._cleanupAudioResources().catch(() => {});
        this._fail(
          new BrowserAudioRecorderError(
            RECORDER_ERROR_CODES.MEMORY_LIMIT_EXCEEDED,
            `Limite di memoria audio superato (${this._config.maxMemoryBytes} byte).`
          )
        );
        return;
      }

      this._pcmChunks.push(msg.samples);
      this._capturedBytes += chunkBytes;
      this._capturedSamples += msg.samples.length;

      if (typeof msg.rms === "number") {
        this._emit("level", "onLevel", { rms: msg.rms });
      }
    };
  }

  _initMediaRecorderFallback(stream, sessionId) {
    this._captureMode = "mediarecorder";
    const MediaRecCtor = this._deps.MediaRecorder;
    const mr = new MediaRecCtor(stream);
    mr.ondataavailable = (ev) => {
      if (sessionId !== this._sessionId) return;
      if (ev && ev.data && ev.data.size > 0) {
        if (this._capturedBytes + ev.data.size > this._config.maxMemoryBytes) {
          this._cleanupAudioResources().catch(() => {});
          this._fail(
            new BrowserAudioRecorderError(
              RECORDER_ERROR_CODES.MEMORY_LIMIT_EXCEEDED,
              `Limite di memoria audio superato (${this._config.maxMemoryBytes} byte).`
            )
          );
          return;
        }
        this._mediaChunks.push(ev.data);
        this._capturedBytes += ev.data.size;
      }
    };
    mr.start(250);
    this._mediaRecorder = mr;
  }

  /**
   * Stop recording, release microphone immediately, convert audio to 16 kHz mono 16-bit WAV.
   * If called during requesting_permission, cancels cleanly and returns null.
   * @returns {Promise<object | null>}
   */
  async stop() {
    if (this._state === RECORDER_STATES.DISPOSED) {
      throw new BrowserAudioRecorderError(RECORDER_ERROR_CODES.DISPOSED, "Il registratore è stato dismesso.");
    }

    // Stop during permission prompt -> cleanly abort pending permission
    if (this._state === RECORDER_STATES.REQUESTING_PERMISSION) {
      await this.cancel();
      return null;
    }

    if (this._state !== RECORDER_STATES.RECORDING) {
      throw new BrowserAudioRecorderError(
        RECORDER_ERROR_CODES.INVALID_STATE,
        `Impossibile fermare la registrazione nello stato '${this._state}'.`
      );
    }

    const sessionId = this._sessionId;
    this._setState(RECORDER_STATES.STOPPING);
    this._clearTimers();

    // Flush final audio frames before releasing hardware
    if (this._captureMode === "worklet" && this._workletNode && this._workletNode.port) {
      await new Promise((resolve) => {
        const prevHandler = this._workletNode.port.onmessage;
        const flushTimer = setTimeout(resolve, 150);
        this._workletNode.port.onmessage = (event) => {
          if (typeof prevHandler === "function") prevHandler(event);
          if (event && event.data && event.data.type === "flushed") {
            clearTimeout(flushTimer);
            resolve();
          }
        };
        try {
          this._workletNode.port.postMessage({ type: "stop" });
        } catch {
          clearTimeout(flushTimer);
          resolve();
        }
      });
    } else if (this._captureMode === "mediarecorder" && this._mediaRecorder) {
      await new Promise((resolve) => {
        const mr = this._mediaRecorder;
        if (!mr || mr.state === "inactive") {
          resolve();
          return;
        }
        mr.onstop = () => resolve();
        try {
          mr.stop();
        } catch {
          resolve();
        }
      });
    }

    // Check if cancelled while stopping
    if (sessionId !== this._sessionId || this._state !== RECORDER_STATES.STOPPING) {
      await this._cleanupAudioResources();
      return null;
    }

    // Snapshot buffers & immediately release microphone and AudioContext
    const mode = this._captureMode;
    const pcmChunks = this._pcmChunks;
    const mediaChunks = this._mediaChunks;
    const inputSampleRate = this._inputSampleRate;
    const ctxForDecode = mode === "mediarecorder" ? this._audioContext : null;

    if (mode === "worklet") {
      await this._cleanupAudioResources({ keepBuffers: false });
    } else {
      // Stop mic tracks immediately; keep AudioContext briefly only for decodeAudioData
      this._stopStreamTracks(this._stream);
      this._stream = null;
    }

    if (sessionId !== this._sessionId) return null;
    this._setState(RECORDER_STATES.PROCESSING);
    const procStart = nowMs();

    try {
      let monoFloat32;
      let effectiveInputRate = inputSampleRate;

      if (mode === "worklet") {
        const maxInputSamples = Math.floor((this._config.maxDurationMs / 1000) * inputSampleRate);
        monoFloat32 = mergeFloat32Chunks(pcmChunks, maxInputSamples);
      } else {
        const BlobCtor = this._deps.Blob;
        const rawBlob = new BlobCtor(mediaChunks);
        const rawAb = await rawBlob.arrayBuffer();
        const decoded = await ctxForDecode.decodeAudioData(rawAb);
        effectiveInputRate = decoded.sampleRate;
        const channels = [];
        for (let ch = 0; ch < decoded.numberOfChannels; ch += 1) {
          channels.push(decoded.getChannelData(ch));
        }
        monoFloat32 = downmixToMono(channels);
        await this._cleanupAudioResources({ keepBuffers: false });
      }

      // Check cancellation during processing
      if (sessionId !== this._sessionId || this._state !== RECORDER_STATES.PROCESSING) {
        return null;
      }

      if (!monoFloat32 || monoFloat32.length === 0) {
        throw new BrowserAudioRecorderError(
          RECORDER_ERROR_CODES.EMPTY_AUDIO,
          "Nessun dato audio acquisito dal microfono."
        );
      }

      const actualDurationMs = Math.round((monoFloat32.length / effectiveInputRate) * 1000);
      if (actualDurationMs < this._config.minDurationMs) {
        throw new BrowserAudioRecorderError(
          RECORDER_ERROR_CODES.TOO_SHORT,
          `Registrazione troppo breve (${actualDurationMs} ms). Durata minima: ${this._config.minDurationMs} ms.`
        );
      }

      const encoded = encodeFloat32ToWav(monoFloat32, effectiveInputRate, {
        maxDurationMs: this._config.maxDurationMs,
      });

      if (sessionId !== this._sessionId || this._state !== RECORDER_STATES.PROCESSING) {
        return null;
      }

      const BlobCtor = this._deps.Blob;
      const wavBlob = typeof BlobCtor === "function" ? new BlobCtor([encoded.wavArrayBuffer], { type: "audio/wav" }) : null;
      const processingTimeMs = Number((nowMs() - procStart).toFixed(2));

      this._setState(RECORDER_STATES.IDLE);

      return {
        wavBlob,
        wavArrayBuffer: encoded.wavArrayBuffer,
        durationMs: encoded.durationMs,
        sampleRate: TARGET_SAMPLE_RATE,
        channels: TARGET_CHANNELS,
        bitsPerSample: TARGET_BITS_PER_SAMPLE,
        sizeBytes: encoded.sizeBytes,
        sampleCount: encoded.sampleCount,
        inputSampleRate: effectiveInputRate,
        processingTimeMs,
      };
    } catch (err) {
      await this._cleanupAudioResources({ keepBuffers: false });
      if (sessionId !== this._sessionId || this._state === RECORDER_STATES.IDLE || this._state === RECORDER_STATES.DISPOSED) {
        return null;
      }
      throw this._fail(err);
    }
  }

  /**
   * Cancel any in-progress permission request, recording, or processing and release all resources.
   * @returns {Promise<void>}
   */
  async cancel() {
    if (this._state === RECORDER_STATES.DISPOSED) return;
    this._sessionId += 1;
    await this._cleanupAudioResources({ keepBuffers: false });
    if (this._state !== RECORDER_STATES.DISPOSED) {
      this._setState(RECORDER_STATES.IDLE);
    }
  }

  /**
   * Permanently dispose the recorder and release all hardware/memory/listeners.
   * @returns {Promise<void>}
   */
  async dispose() {
    if (this._state === RECORDER_STATES.DISPOSED) return;
    this._sessionId += 1;
    await this._cleanupAudioResources({ keepBuffers: false });
    this._callbacks = {
      onStateChange: null,
      onDuration: null,
      onLevel: null,
      onError: null,
      onMaxDuration: null,
    };
    this._setState(RECORDER_STATES.DISPOSED);
  }
}

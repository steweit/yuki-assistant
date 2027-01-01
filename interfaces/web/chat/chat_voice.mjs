// Load before enabling the microphone. No audio resources are created on load.
import {BrowserAudioRecorder} from "./browser_audio_recorder.mjs";
window.installVoiceRecorder(BrowserAudioRecorder);

import os
import sys
import time
import json
import warnings
from pathlib import Path
from contextlib import redirect_stdout
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.speech import DEFAULTS, VOICES, language_code, segments, settings

PREPARE="--prepare" in sys.argv
if not PREPARE:
    os.environ["HF_HUB_OFFLINE"]="1"
else:
    os.environ.pop("HF_HUB_OFFLINE",None)
warnings.filterwarnings("ignore",message=r"dropout option adds dropout after all but last recurrent layer.*",category=UserWarning,module=r"torch\.nn\.modules\.rnn")
warnings.filterwarnings("ignore",message=r"`torch\.nn\.utils\.weight_norm` is deprecated.*",category=FutureWarning,module=r"torch\.nn\.utils\.weight_norm")
REPO="hexgrad/Kokoro-82M"

class SpeechEngine:
    def __init__(self):
        import numpy as np
        import soundfile as sf
        from kokoro import KPipeline
        self.np=np;self.sf=sf;self.pipeline_class=KPipeline
        self.pipelines={"i":KPipeline(lang_code="i",device="cpu",repo_id=REPO)}
        self.model=self.pipelines["i"].model
        self.dictionary=None
        self.render("Ciao.", "it", DEFAULTS["it"])

    def pipeline(self, code):
        if code not in self.pipelines:
            self.pipelines[code]=self.pipeline_class(lang_code=code,model=self.model,repo_id=REPO)
        return self.pipelines[code]

    def render(self,text,lang,opts):
        voice=opts["voice"];code=language_code(lang,voice)
        chunks=[r.audio.detach().cpu().numpy() for r in self.pipeline(code)(text,voice=voice,speed=opts["speed"]) if r.audio is not None]
        if not chunks: raise RuntimeError("Kokoro non ha prodotto audio.")
        return self.np.concatenate(chunks)

    def synth(self,text,output,opts):
        # Optional dictionary, lazily loaded only when Latin text needs routing.
        if self.dictionary is None:
            try:
                import cmudict
                self.dictionary=set(cmudict.words())
            except ImportError:
                self.dictionary=set()
        audio=[];failed=set()
        for lang,part in segments(text,self.dictionary):
            try:
                chunk=self.render(part,lang,opts[lang])
                if audio: audio.append(self.np.zeros(960,dtype=self.np.float32))
                audio.append(chunk)
            except Exception:
                failed.add(lang)
        if not audio:
            raise RuntimeError("Sintesi non disponibile per "+", ".join(sorted(failed))+". Esegui la preparazione multilingue.")
        data=self.np.concatenate(audio)
        self.sf.write(output,data,24000,subtype="PCM_16")
        return len(data)/24000,sorted(failed)

def main():
    protocol=sys.stdout
    def send(data): print(json.dumps(data,ensure_ascii=False),file=protocol,flush=True)
    try:
        start=time.perf_counter()
        with redirect_stdout(sys.stderr):
            engine=SpeechEngine()
            if PREPARE:
                samples={"it":"Ciao, sono Yuki.","en":"Hello, this is a voice test.","ja":"こんにちは。日本語のテストです。"}
                for lang,voices in VOICES.items():
                    for voice in voices:
                        engine.render(samples[lang],lang,{"voice":voice,"speed":1.0})
                        print("Voce verificata:",voice,file=sys.stderr,flush=True)
        if PREPARE:
            print("Preparazione Kokoro completata.",file=sys.stderr);return 0
        send({"ok":True,"event":"ready","startup_s":time.perf_counter()-start})
    except Exception as exc:
        send({"ok":False,"error":str(exc)});return 1
    for line in sys.stdin:
        try:
            request=json.loads(line);start=time.perf_counter()
            opts=settings(request.get("speech",DEFAULTS))
            with redirect_stdout(sys.stderr):
                duration,failed=engine.synth(request["text"],request["output"],opts)
            send({"ok":True,"event":"audio","generation_s":time.perf_counter()-start,"audio_s":duration,"unavailable_languages":failed})
        except Exception as exc:
            send({"ok":False,"error":str(exc)})
    return 0
if __name__=="__main__": sys.exit(main())

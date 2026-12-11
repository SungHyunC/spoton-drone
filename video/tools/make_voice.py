"""Make the film's narration: every caption of tools/build_captions.py spoken by ElevenLabs'
text-to-speech, placed where its caption starts, and the captions timed to the words.

    ELEVENLABS_API_KEY=... <python> tools/make_voice.py [--plan] [scene ...]

voice/voice.json holds each caption as the voice should say it ('say') and the voice's
settings (see its note). Each caption is sent to ElevenLabs' text-to-speech API with the
captions before and after it in its scene, so it is spoken as part of them. Of its takes,
from the seed 'seed' up to 'tries' of them, it keeps the first in which Whisper (large-v3
turbo) hears its words. It shapes the take as voice-over usually is (rubberband at the
scene's tempo, a high-pass, phase rotation and 3:1 compression), finds every word with
torchaudio's MMS_FA aligner, shortens the pauses between words to at most 'gaps' seconds
(after a full stop or colon, after a comma, or between two words; only silence is cut),
trims the take to its words, sets it to 'lufs' and limits it to 'peak' dBTP. A caption's
voice starts at the caption's time in CAPS (or at its 'at', when voice.json gives one), or
'pause' seconds after the caption before it in its scene, whichever is later; a scene whose
voice would not end END_MARGIN before the scene does is spoken a little faster, at most at
'tempo_max'. Takes are cached in .media/voice/ (git-ignored), so a second run only places
them again.

--plan places nothing: per scene it prints how long the narration is at tempo 1, the tempo
that would fit it, and how many seconds the scene lacks at 'tempo_max'.

It needs a Python with PyTorch (CUDA), torchaudio, transformers, librosa, soundfile, scipy and
pyloudnorm, and ffmpeg with the rubberband filter on the PATH; Whisper and the aligner download
on first use. It writes:

    film/assets/voice/<scene>.wav  the scene's narration, 24 kHz mono, from its first word
    voice/times.json               where each file starts in the film, its loudness and true
                                   peak, when each caption is spoken, and each caption's on and
                                   off times (tools/build_captions.py reads them)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from itertools import pairwise
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

from build_captions import CAPS, SCENES, read_floor  # noqa: E402

SR = 24000  # ElevenLabs' pcm_24000, kept in the files
ASR_SR = 16000  # Whisper's and the aligner's
PAD = (0.04, 0.14)  # sound kept before a take's first word and after its last
LEAD = 0.12  # a caption shows this long before its first word
HOLD = 0.6  # and stays this long after its last word, unless the next one comes
GAP = 0.05  # at least this between two captions
TAIL = 1.0  # a scene's last caption stays this long after its words
SCENE_EDGE = 0.15  # a caption leaves at least this long before its scene ends
END_MARGIN = 0.2  # a scene's narration ends at least this long before the scene does
SILENCE_DB = 48.0  # a pause is cut only where the take is this far under its loud frames
HOP = 0.01  # s, the step at which the take's level is read for that
KEEP = 0.03  # s of silence kept at each side of a cut
FADE = 0.01  # s, the crossfade at a cut
# what Whisper writes for a few spoken forms, the captions' own forms, and homophones
SAME = [("read me", "readme"), ("dev ctl", "devctl"), ("dev control", "devctl"),
        ("spot on", "spoton"), ("ms", "millisecond"), ("milliseconds", "millisecond"),
        ("seconds", "second"), ("m s", "meters per second"), ("cm", "centimeters"),
        ("break", "brake"), ("breaks", "brakes")]


def spoken_words(text: str) -> list[str]:
    """The words of a spoken form as the aligner reads them: a to z and the apostrophe."""
    return re.findall(r"[a-z']+", text.lower().replace("-", " "))


def pause_kinds(text: str) -> list[str]:
    """What stands between each two neighbouring words of spoken_words(text): 'stop' (. ! ? ;
    or :), 'comma' (a comma or a dash) or 'word' (a space)."""
    s = text.lower().replace("-", " ")
    words = list(re.finditer(r"[a-z']+", s))
    out = []
    for a, b in pairwise(words):
        sep = s[a.end():b.start()]
        out.append("stop" if re.search(r"[.!?;:]", sep) else
                   "comma" if re.search("[,–—]", sep) else "word")
    return out


class Voice:
    def __init__(self, v: dict) -> None:
        import torch
        import torchaudio
        from transformers import pipeline
        from transformers.models.whisper.english_normalizer import EnglishTextNormalizer

        if v.get("engine") != "elevenlabs":
            raise SystemExit(f"voice: unknown engine {v.get('engine')!r}")
        self.key = os.environ.get("ELEVENLABS_API_KEY", "")
        self.v, self.torch, self.ta = v, torch, torchaudio
        self.asr = pipeline("automatic-speech-recognition", model="openai/whisper-large-v3-turbo",
                            dtype=torch.float16, device="cuda:0")
        self.norm = EnglishTextNormalizer(self.asr.tokenizer.english_spelling_normalizer)
        fa = torchaudio.pipelines.MMS_FA
        self.fa, self.fa_tok, self.fa_align = (fa.get_model(with_star=False).to("cuda"),
                                               fa.get_tokenizer(), fa.get_aligner())
        self.cache = HERE / ".media" / "voice"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.chars = 0  # characters sent to the API in this run

    def words(self, text: str) -> list[str]:
        s = self.norm(re.sub(r"([a-z])([A-Z0-9])", r"\1 \2", text))  # "SpotOn" is "Spot On"
        s = re.sub(r"\b([a-z]) (?=[a-z]\b)", r"\1", s)  # spelled letters: "q n x" is "qnx"
        for a, b in SAME:
            s = re.sub(rf"\b{a}\b", b, s)
        return s.split()

    def make(self, text: str, seed: int, before: str, after: str) -> np.ndarray:
        """A take of text: made once, then read from the cache."""
        v = self.v
        key = json.dumps([v["engine"], v["model"], v["voice_id"], v["settings"], text, seed,
                          before, after], sort_keys=True)
        path = self.cache / f"{hashlib.sha1(key.encode()).hexdigest()[:16]}.wav"
        if not path.exists():
            import soundfile as sf
            sf.write(path, self.eleven(text, seed, before, after), SR, subtype="PCM_16")
        wav, sr = self.ta.load(str(path))
        assert sr == SR
        return wav[0].numpy()

    def eleven(self, text: str, seed: int, before: str, after: str) -> np.ndarray:
        """text spoken by ElevenLabs' text-to-speech API, as 16-bit PCM at SR."""
        import urllib.error
        import urllib.request
        if not self.key:
            raise SystemExit("voice: set ELEVENLABS_API_KEY (a take is not in the cache)")
        v = self.v
        body = {"text": text, "model_id": v["model"], "seed": seed,
                "voice_settings": v["settings"]}
        if before:
            body["previous_text"] = before
        if after:
            body["next_text"] = after
        req = urllib.request.Request(
            f"https://api.elevenlabs.io/v1/text-to-speech/{v['voice_id']}?output_format=pcm_{SR}",
            data=json.dumps(body).encode(), method="POST",
            headers={"xi-api-key": self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                pcm = r.read()
        except urllib.error.HTTPError as e:
            raise SystemExit(f"ElevenLabs: HTTP {e.code}: {e.read()[:300]!r}") from None
        self.chars += len(text)
        return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768

    def heard(self, audio: np.ndarray) -> str:
        import librosa
        r = self.asr({"raw": librosa.resample(audio, orig_sr=SR, target_sr=ASR_SR),
                      "sampling_rate": ASR_SR}, generate_kwargs={"language": "en"})
        return r["text"].strip()

    def wrong(self, said: str, c: dict) -> int:
        """How many words of what Whisper heard differ from the caption, read either as the
        voice says it or as it is shown (the normalizer reads numbers and units both ways)."""
        got = self.words(said)
        return min(edit_distance(self.words(c["say"]), got),
                   edit_distance(self.words(c["text"]), got))

    def take(self, c: dict, tempo: float, before: str, after: str) -> tuple:
        """The first take of caption c that Whisper hears right, as made and once shaped at
        tempo (with c's 'shortest': the shortest such take), else the one with the fewest
        wrong words, as (audio, seed, what Whisper heard, wrong words)."""
        best, shortest = None, c.get("shortest", False)
        for k in range(self.v["tries"]):
            seed = c.get("seed", self.v["seed"]) + k
            audio = self.make(c["say"], seed, before, after)
            said = self.heard(audio)
            wrong = self.wrong(said, c)
            if wrong == 0:
                said = self.heard(shape(audio, tempo))
                wrong = self.wrong(said, c)
            if best is None or (wrong, len(audio) if shortest else 0) < (
                    best[3], len(best[0]) if shortest else 0):
                best = (audio, seed, said, wrong)
            if wrong == 0 and not shortest:
                break
        return best

    def align(self, audio: np.ndarray, words: list[str]) -> list[tuple[float, float]]:
        """Start and end (s) of every word in audio."""
        import librosa
        x = self.torch.from_numpy(librosa.resample(audio, orig_sr=SR, target_sr=ASR_SR))
        with self.torch.inference_mode():
            emission, _ = self.fa(x[None].to("cuda"))
            spans = self.fa_align(emission[0], self.fa_tok(words))
        ratio = x.shape[0] / emission.shape[1] / ASR_SR
        return [(s[0].start * ratio, s[-1].end * ratio) for s in spans]


def edit_distance(a: list[str], b: list[str]) -> int:
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (x != y))
    return d[len(b)]


def shape(audio: np.ndarray, tempo: float) -> np.ndarray:
    """A take as voice-over usually is, through ffmpeg: sped up (tempo > 1) by rubberband with
    pitch and formants kept, high-passed at 70 Hz, its phase rotated (four all-pass stages at
    180 Hz make a voice's peaks more even) and compressed 3:1 above -24 dBFS RMS, so that the
    limiter after it only catches the odd peak. The take comes in at -20 LUFS."""
    import soundfile as sf
    chain = ([f"rubberband=tempo={tempo}:transients=smooth:detector=soft:formant=preserved"
              ":pitchq=quality"] if tempo != 1.0 else [])
    chain += ["highpass=f=70"] + ["allpass=f=180:width_type=q:w=0.7"] * 4
    chain += ["acompressor=threshold=-24dB:ratio=3:attack=3:release=100:knee=6:detection=rms"]
    audio = audio * 10 ** ((-20.0 - loudness(audio)) / 20)
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = Path(tmp) / "in.wav", Path(tmp) / "out.wav"
        sf.write(src, audio, SR, subtype="FLOAT")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af", ",".join(chain),
                        "-c:a", "pcm_f32le", str(dst)], check=True)
        out, sr = sf.read(dst, dtype="float32")
    assert sr == SR
    return out


def tighten(audio: np.ndarray, w: list, kinds: list[str], caps: dict) -> tuple:
    """A take's pauses between words cut down to caps[kind] seconds (word start to word start
    minus the word's end, as the aligner finds them). Only silence is cut: the longest run in
    the pause that stays SILENCE_DB under the take's loud frames, less KEEP at each side, joined
    with a FADE crossfade. Spelled letters and a word's fading end are not silent, so they stay.
    Returns the audio and the words' spans in it."""
    hop = int(HOP * SR)
    power = np.convolve(audio.astype(np.float64) ** 2, np.ones(2 * hop) / (2 * hop), mode="same")
    level = 10 * np.log10(power[::hop] + 1e-12)  # frame f: the 2 hops around sample f * hop
    quiet = level < np.percentile(level, 95) - SILENCE_DB
    keep, fade = int(KEEP * SR), int(FADE * SR)
    cuts = []  # (first sample removed, samples removed, first word after the cut)
    for k, kind in enumerate(kinds):
        extra = int(((w[k + 1][0] - w[k][1]) - caps[kind]) * SR)
        if extra <= 0:
            continue
        f0, f1 = int(np.ceil(w[k][1] / HOP)), min(int(w[k + 1][0] / HOP) + 1, len(quiet))
        best, run = (0, 0), None
        for f in range(f0, f1 + 1):
            if f < f1 and quiet[f]:
                if run is None:
                    run = f
            elif run is not None:
                if f - run > best[1] - best[0]:
                    best = (run, f)
                run = None
        a, b = best[0] * hop + keep, (best[1] - 1) * hop - keep
        n = min(extra, b - a - fade)
        if n > fade:
            cuts.append((a + (b - a - n - fade) // 2, n, k + 1))
    if not cuts:
        return audio, w
    ramp = np.linspace(0.0, 1.0, fade, dtype=audio.dtype)
    out, pos = [], 0
    for c0, n, _ in cuts:  # samples c0 to c0 + n go; the join is crossfaded over FADE
        join = audio[c0:c0 + fade] * (1 - ramp) + audio[c0 + n:c0 + n + fade] * ramp
        out += [audio[pos:c0], join]
        pos = c0 + n + fade
    out.append(audio[pos:])
    spans = [list(x) for x in w]
    for _, n, first in cuts:
        for x in spans[first:]:
            x[0] -= n / SR
            x[1] -= n / SR
    return np.concatenate(out), [tuple(x) for x in spans]


def limit(audio: np.ndarray, ceiling_db: float) -> np.ndarray:
    """Peaks over ceiling_db (dBTP) brought down to it: 3 ms look-ahead, 60 ms release. The
    peaks are read 4 times oversampled, as true peak is."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    from scipy.signal import resample_poly
    look = int(0.003 * SR)
    peak = np.abs(resample_poly(audio, 4, 1)).reshape(-1, 4).max(axis=1)
    want = np.minimum(1.0, 10 ** (ceiling_db / 20) / np.maximum(peak, 1e-9))
    hold = minimum_filter1d(want, size=2 * look + 1)  # down before the peak arrives
    rel, cur, gain = np.exp(-1.0 / (0.06 * SR)), 1.0, np.empty_like(hold)
    for i, w in enumerate(hold):
        cur = w if w < cur else w + (cur - w) * rel
        gain[i] = cur
    return audio * uniform_filter1d(gain, size=look)


def loudness(audio: np.ndarray) -> float:
    import pyloudnorm
    return float(pyloudnorm.Meter(SR).integrated_loudness(audio))


def true_peak(audio: np.ndarray) -> float:
    from scipy.signal import resample_poly
    return float(20 * np.log10(np.max(np.abs(resample_poly(audio, 4, 1))) + 1e-12))


def place(voice: Voice, v: dict, takes: list, tempo: float) -> tuple[list, list, float]:
    """A scene's takes shaped at tempo, trimmed to their words and placed (film seconds): each
    caption at its time in CAPS, or 'pause' after the one before. Returns (start, audio, seed)
    per caption, (first word, last word) per caption, and where the last one ends."""
    placed, spans, t_end = [], [], None
    for c, at, audio, seed in takes:
        audio = shape(audio, tempo)
        w = voice.align(audio, spoken_words(c["say"]))
        audio, w = tighten(audio, w, pause_kinds(c["say"]), v["gaps"])
        a0, a1 = max(0.0, w[0][0] - PAD[0]), min(len(audio) / SR, w[-1][1] + PAD[1])
        audio = audio[int(a0 * SR):int(a1 * SR)].copy()
        ramp = int(0.02 * SR)
        audio[:ramp // 4] *= np.linspace(0, 1, ramp // 4)
        audio[-ramp:] *= np.linspace(1, 0, ramp)
        audio = limit(audio * 10 ** ((v["lufs"] - loudness(audio)) / 20), v["peak"])
        t0 = at if t_end is None else max(at, t_end + v["pause"])
        spans.append((t0 + w[0][0] - a0, t0 + w[-1][1] - a0))
        placed.append((t0, audio, seed))
        t_end = t0 + len(audio) / SR
    return placed, spans, t_end


def fit(voice: Voice, v: dict, takes: list, end: float, lo: float, hi: float) -> tuple:
    """The slowest tempo from lo to hi, in steps of 0.01, at which the scene's voice ends by
    end, with its placement; None for the tempo if even hi does not fit."""
    steps = round((hi - lo) / 0.01)
    found = None
    a, b = 0, steps
    while a <= b:
        m = (a + b) // 2
        tempo = round(lo + 0.01 * m, 2)
        p = place(voice, v, takes, tempo)
        if p[2] <= end:
            found, b = (tempo, p), m - 1
        else:
            a = m + 1
    if found is None:
        return None, place(voice, v, takes, hi)
    return found


def caption_times(spans: list[tuple[float, float]], shown: list[int], scene_end: float,
                  prev_off: float) -> list[list[float]]:
    """Each caption's on and off time (film seconds) from its words' first and last word and
    the number of words it shows: on LEAD before its first word, off HOLD after its last (TAIL
    for a scene's last caption), at least read_floor(n) after it came on, never on top of the
    next one."""
    out: list[list[float]] = []
    for i, ((w0, w1), n) in enumerate(zip(spans, shown, strict=True)):
        a = max(w0 - LEAD, (out[-1][1] if out else prev_off) + GAP)
        if i + 1 < len(spans):
            b = max(min(w1 + HOLD, spans[i + 1][0] - LEAD - GAP), w1)
        else:
            b = min(w1 + TAIL, scene_end - SCENE_EDGE)
        b = max(b, a + read_floor(n))
        if a - (w0 - LEAD) > 0.25:
            print(f"    caption at {w0:.2f} s shows {a - w0:+.2f} s after its first word")
        if b > scene_end - 0.05:
            raise SystemExit(f"the caption at {w0:.2f} s would stay past its scene's end")
        out.append([round(a, 2), round(b, 2)])
    return out


def main(argv: list[str]) -> int:
    import soundfile as sf

    plan = "--plan" in argv
    only = {a for a in argv if not a.startswith("--")}
    spec = json.loads((HERE / "voice" / "voice.json").read_text(encoding="utf-8"))
    v, caps = spec["voice"], spec["captions"]
    if [c["text"] for c in caps] != [t for _, _, t in CAPS]:
        raise SystemExit("voice.json's captions differ from CAPS in tools/build_captions.py")
    times_path = HERE / "voice" / "times.json"
    data = (json.loads(times_path.read_text(encoding="utf-8")) if times_path.exists()
            else {"scenes": {}, "captions": [[a, b] for a, b, _ in CAPS]})
    out_dir = HERE / "film" / "assets" / "voice"
    out_dir.mkdir(parents=True, exist_ok=True)
    voice = Voice(v)
    prev_off = 0.0
    for sid, s0, dur in SCENES:
        idx = [i for i, (a, _, _) in enumerate(CAPS) if s0 <= a < s0 + dur]
        if not idx or (only and sid not in only):
            if idx:
                prev_off = data["captions"][idx[-1]][1]
            continue
        says = [caps[i]["say"] for i in idx]
        takes = []
        for k, i in enumerate(idx):
            audio, seed, said, wrong = voice.take(caps[i], v["tempo"], " ".join(says[:k]),
                                                  " ".join(says[k + 1:]))
            mark = "ok" if wrong == 0 else f"{wrong} WORDS DIFFER"
            print(f"{sid} #{i} seed {seed} {mark}: {said}")
            takes.append((caps[i], caps[i].get("at", CAPS[i][0]), audio, seed))
        end = s0 + dur - END_MARGIN
        if plan:
            p1 = place(voice, v, takes, 1.0)
            need, _ = fit(voice, v, takes, end, 1.0, 1.5)
            pmax = place(voice, v, takes, v["tempo_max"])
            print(f"{sid}: voice {takes[0][1]:.2f}-{p1[2]:.2f} s at tempo 1, scene ends "
                  f"{s0 + dur:.2f} s; fits at tempo {need}; at tempo {v['tempo_max']} it "
                  f"lacks {max(0.0, pmax[2] - end):.2f} s")
            for (t0, a, _), i, tk in zip(p1[0], idx, takes, strict=True):
                print(f"    #{i} at {tk[1]:6.2f}: {t0:6.2f}-{t0 + len(a) / SR:6.2f} s "
                      "at tempo 1")
            continue
        tempo, (placed, spans, t_end) = fit(voice, v, takes, end, v["tempo"], v["tempo_max"])
        if tempo is None:
            raise SystemExit(f"{sid}: the narration ends at {t_end:.2f} s, after "
                             f"{end:.2f} s, even at tempo {v['tempo_max']}")
        for (t0, a, _), i, tk in zip(placed, idx, takes, strict=True):
            print(f"    #{i} at {tk[1]:6.2f}: {t0:6.2f}-{t0 + len(a) / SR:6.2f} s")
        f0 = placed[0][0]
        buf = np.zeros(int(round((t_end - f0) * SR)) + 1, dtype=np.float32)
        for t0, audio, _ in placed:
            off = int(round((t0 - f0) * SR))
            buf[off:off + len(audio)] += audio[:len(buf) - off]
        sf.write(out_dir / f"{sid}.wav", buf, SR, subtype="PCM_16")
        said = voice.heard(buf)  # the whole scene, heard once more as it will play
        wrong = min(edit_distance(voice.words(" ".join(says)), voice.words(said)),
                    edit_distance(voice.words(" ".join(caps[i]["text"] for i in idx)),
                                  voice.words(said)))
        if wrong:
            print(f"{sid}: in the whole scene Whisper hears {wrong} words differ: {said}")
        times = caption_times(spans, [len(CAPS[i][2].split()) for i in idx], s0 + dur,
                              prev_off)
        for i, ab in zip(idx, times, strict=True):
            data["captions"][i] = ab
        prev_off = times[-1][1]
        entry = {
            "file": f"assets/voice/{sid}.wav", "start": round(f0, 3),
            "length": round(len(buf) / SR, 3), "lufs": round(loudness(buf), 2),
            "tp": round(true_peak(buf), 2), "tempo": tempo,
            "spoken": [[round(t0, 3), round(t0 + len(a) / SR, 3), seed] for t0, a, seed in placed],
        }
        data["scenes"][sid] = entry
        print(f"{sid}: {f0:.2f}-{t_end:.2f} s, scene ends {s0 + dur:.2f} s, tempo {tempo}, "
              f"{entry['lufs']} LUFS, {entry['tp']} dBTP")
    print(f"characters sent to ElevenLabs in this run: {voice.chars}")
    if plan:
        return 0
    data["note"] = ("Written by tools/make_voice.py from voice/voice.json, in film seconds: "
                    "where each scene's narration file starts, its length, loudness (LUFS) and "
                    "true peak (dBTP), the tempo it is spoken at, when each caption is spoken "
                    "(start, end, seed), and each caption's on and off time in the order of CAPS.")
    data["voice"] = v
    order = [sid for sid, _, _ in SCENES]
    data["scenes"] = {k: data["scenes"][k] for k in order if k in data["scenes"]}
    lines = ["{", f'  "note": {json.dumps(data["note"])},',
             f'  "voice": {json.dumps(v)},', '  "scenes": {']
    rows = [f'    {json.dumps(k)}: {json.dumps(e)}' for k, e in data["scenes"].items()]
    lines += [",\n".join(rows), "  },", '  "captions": [']
    lines += [",\n".join(f"    [{a:g}, {b:g}]" for a, b in data["captions"]), "  ]", "}"]
    times_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

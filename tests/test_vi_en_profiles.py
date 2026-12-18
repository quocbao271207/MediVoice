import functools
import time
import unittest
from src.eval.vi_en_profile import select
from types import SimpleNamespace

from src.eval.vi_en_retry import translate_with_retry


class SentenceError(Exception):
    def __init__(self,status,message):
        self.status=status
        self.message=message
        super().__init__(message)


class RetryTest(unittest.TestCase):
    def run_case(self,errors,timeout=60):
        trace=SimpleNamespace(audio_in_s=2)
        self.trace=trace
        audio=object()
        self.calls=[]
        def translate(pipe,wav,src,tgt,deadline,tr,output,rid,log):
            self.calls.append((wav,deadline))
            if errors:
                raise SentenceError(*errors.pop(0))
            tr.output_text='completed'
        module=SimpleNamespace(SentenceError=SentenceError,Trace=SimpleNamespace,translate_to_wav=translate)
        module.translate_to_wav=functools.partial(translate_with_retry,module,original=translate)
        module.translate_to_wav(None,audio,'vi','en',time.monotonic()+timeout,trace,None,'item',lambda *_:None)

    def test_success(self):
        self.run_case([])
        self.assertEqual(len(self.calls),1)

    def test_transient(self):
        for code in ['ASR lỗi worker_busy: wait','MT lỗi worker_exception: WinError 32',
                     'TTS lỗi RuntimeError: device busy']:
            self.run_case([('error',code)])
            self.assertEqual(len(self.calls),2)
            self.assertEqual(self.calls[0],self.calls[1])
            self.assertEqual(self.trace.output_text,'completed')
            self.assertEqual(self.trace.retry_attempts[1]['status'],'ok')

    def test_never_more_than_two(self):
        with self.assertRaises(SentenceError):
            self.run_case([('error','ASR lỗi worker_busy: retry')]*3)
        self.assertEqual(len(self.calls),2)

    def test_do_not_bypass(self):
        for failure in [('empty','Cổng an toàn lâm sàng chặn bản dịch'),
                        ('empty','ASR không nhận được lời nói'),
                        ('timeout','Hết giờ'),
                        ('error','ASR lỗi worker_exception: ValueError invalid WAV'),
                        ('error','TTS lỗi RuntimeError: invalid WAV, device busy'),
                        ('error','MT lỗi safety_blocked: blocked'),
                        ('error','ASR lỗi asr_runtime_error: unknown issue')]:
            with self.assertRaises(SentenceError):
                self.run_case([failure])
            self.assertEqual(len(self.calls),1)

    def test_deadline(self):
        with self.assertRaises(SentenceError):
            self.run_case([('error','MT lỗi worker_busy: wait')],timeout=.05)
        self.assertEqual(len(self.calls),1)
        with self.assertRaises(SentenceError):
            self.run_case([],timeout=-1)
        self.assertEqual(len(self.calls),0)


class ProfileSelection(unittest.TestCase):
    def profile(self, directions, name="auto", platform="win32", ram=4_000_000_000):
        return select([{"direction": d, "audio": "clip.WAV"} for d in directions], name, platform, ram)

    def test_grouped(self):
        self.assertEqual(self.profile(["vi2en"] * 100 + ["en2vi"] * 100), "compact_retry")

    def test_switches(self):
        turns = ["vi2en", "en2vi"] * 6
        self.assertEqual(self.profile(turns), "resident")
        self.assertEqual(self.profile(turns, ram=2_000_000_000), "compact_retry")
        self.assertEqual(self.profile(turns, "compact_retry"), "compact_retry")
        self.assertEqual(self.profile(turns, "stock"), "stock")

    def test_other_inputs_unchanged(self):
        for directions in ([], ["en2vi", "vi2ko"], ["zh2vi"], ["vi2zh"], ["ko2vi"], ["unknown"]):
            self.assertEqual(self.profile(directions, "resident"), "stock")
        self.assertEqual(self.profile(["vi2en"], platform="linux"), "stock")
        self.assertEqual(self.profile(["vi2en"], name="invalid"), "stock")
        self.assertEqual(select([{"direction":"en2vi","audio":"x.mp3"}], "auto", "win32", 6e9), "stock")

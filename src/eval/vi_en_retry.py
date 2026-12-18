"""Shared, single-retry policy for the file evaluator. No changes to inference or text."""
import re
import time


_TRANSIENT_CODES = frozenset({'worker_busy', 'worker_empty_response', 'model_not_ready',
                              'asr_not_ready', 'temporarily_unavailable', 'resource_busy'})
_WRAPPED_CODES = frozenset({'asr_bridge_error', 'asr_runtime_error', 'worker_exception',
                            'OSError', 'RuntimeError', 'PermissionError', 'IOError'})
_TRANSIENT_DETAIL = re.compile(
    r'(?:BlockingIOError|ConnectionResetError|BrokenPipeError|Sharing violation|'
    r'WinError (?:32|33|1450)\b|Errno (?:11|16)\b|Resource temporarily unavailable|'
    r'Access is denied because the file is in use|used by another process|'
    r'temporarily unavailable|server busy|device busy)', re.IGNORECASE)
_NORETRY = re.compile(
    r'(?:timeout|timed out|hết giờ|quá 60|cổng an toàn|safety|blocked|'
    r'cancelled|unsupported|invalid|malformed|corrupt|không hợp lệ|'
    r'disk full|no space left|FileNotFoundError|ValueError|not found|unsupported)',
    re.IGNORECASE)
_TASK = re.compile(r'^(ASR|MT|TTS) lỗi ([^:\s]+):\s*(.*)$',re.DOTALL)


def classify(exc):
    message=str(getattr(exc,'message',exc))
    match=_TASK.match(message)
    status=getattr(exc,'status','error')
    if not match:
        stage=next((s for s in ('ASR','MT','TTS') if s in message),'evaluator')
        return stage,status,False
    stage,code,detail=match.groups()
    allowed=(status=='error' and not _NORETRY.search(message)
             and (code in _TRANSIENT_CODES or bool(_TRANSIENT_DETAIL.search(code))
                  or (code in _WRAPPED_CODES and bool(_TRANSIENT_DETAIL.search(detail)))))
    return stage,code,bool(allowed)


def translate_with_retry(ovac,pipe,audio,src,tgt,deadline,trace,output,rid,log,*,original=None):
    """Use one absolute deadline, including any retry. Keep metadata on trace.retry_attempts.

    For a patched evaluator, pass its pre-patch translate_to_wav as original.
    Never retry invalid input, a safety decision, silence, unknown exceptions or timeouts.
    """
    invoke=original if original is not None else ovac.translate_to_wav
    deadline=min(deadline,time.monotonic()+60.0)
    attempts=[]
    trace.retry_attempts=attempts
    for number in (1,2):
        begin=time.monotonic()
        if begin>=deadline:
            raise ovac.SentenceError('timeout','Hết thời gian xử lý WAV.')
        tr=trace if number==1 else ovac.Trace()
        if number==2:
            tr.audio_in_s=trace.audio_in_s
        try:
            invoke(pipe,audio,src,tgt,deadline,tr,output,rid,log)
            if time.monotonic()>deadline:
                raise ovac.SentenceError('timeout','Hết thời gian trước khi hoàn tất WAV.')
        except ovac.SentenceError as exc:
            stage,code,temporary=classify(exc)
            retry=temporary and number==1 and time.monotonic()+.1<deadline
            attempts.append(dict(attempt=number,status=exc.status,stage=stage,code=code,
                                 ms=(time.monotonic()-begin)*1000,will_retry=retry))
            log(rid,f'Attempt {number}, {stage} {code}, retry={retry}, {attempts[-1]["ms"]:.1f} ms')
            if not retry:
                raise
            time.sleep(.05)
            continue
        finally:
            if number==2:
                for k,v in vars(tr).items():
                    setattr(trace,k,v)
        attempts.append(dict(attempt=number,status='ok',stage='WAV',code=None,
                             ms=(time.monotonic()-begin)*1000,will_retry=False))
        return

"""Private stdin/stdout transport for the local Qwen3-TTS model. No network."""
import os,sys,json,struct
from pathlib import Path

ROOT=Path(__file__).resolve().parent
REFERENCE='我在，刚才的动作我还记得。要不要接着试试？这次我可以慢一点。'

def main():
    pipe=sys.stdout.buffer
    sys.stdout=sys.stderr
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1')
    from faster_qwen3_tts import FasterQwen3TTS
    import torch,numpy as np
    torch.set_num_threads(3)
    loc=os.environ.get('RUA_TTS_MODEL','D:/tts_local/models/Qwen3-TTS-12Hz-1.7B-Base')
    if not Path(loc,'model.safetensors').is_file():raise FileNotFoundError('Qwen3-TTS Base')
    model=FasterQwen3TTS.from_pretrained(loc,device='cuda',dtype=torch.bfloat16,
        attn_implementation='sdpa',max_seq_len=512,local_files_only=True)
    for line in sys.stdin.buffer:
        try:
            sid,words=json.loads(line)
            if type(sid)!=int or sid not in (1,2,3,4) or type(words)!=str or not 0<len(words)<=150:raise ValueError()
            ref=ROOT/'assets'/'xinglan'/f'qwen-{sid}.wav'
            torch.manual_seed(142)
            # Prefill the whole sentence to preserve prosody. Decode in 640 ms windows.
            chunks=model.generate_voice_clone_streaming(text=words,language='Chinese',ref_audio=str(ref),
                ref_text=REFERENCE,max_new_tokens=min(310,44+len(words)*6),temperature=.58,
                top_k=25,non_streaming_mode=True,append_silence=False,chunk_size=8)
            try:
                for audio,sr,_ in chunks:
                    x=np.asarray(audio,dtype=np.float32).reshape(-1)
                    if not len(x):continue
                    if sr!=24000 or not np.isfinite(x).all():raise ValueError('invalid audio')
                    # Fixed gain across the whole utterance. No per-window fades or gaps.
                    data=np.clip(x*36500,-32767,32767).astype('<i2').tobytes()
                    pipe.write(struct.pack('<I',len(data))+data);pipe.flush()
                    # The reader runs independently of the sound card. Stop decoding
                    # superseded answers without throwing away the GPU model.
                    if sys.stdin.buffer.read(1)!=b'+':break
            finally:chunks.close()
            pipe.write(struct.pack('<I',0));pipe.flush()
        except (BrokenPipeError,EOFError):
            return
        except Exception as exc:
            print('voice synthesis error',type(exc).__name__,file=sys.stderr,flush=True)
            pipe.write(struct.pack('<I',0xffffffff));pipe.flush()
if __name__=='__main__':main()


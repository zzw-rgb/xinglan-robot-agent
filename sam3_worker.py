"""Isolated offline SAM3 inference. Length-framed input from vision_node, no devices."""
import sys, os, time, json, struct
from pathlib import Path

def main():
    inp,out=sys.stdin.buffer,sys.stdout.buffer
    sys.stdout=sys.stderr
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    import torch,numpy as np,cv2
    from PIL import Image
    from sam3.model_builder import build_sam3_image_model
    from sam3.model.sam3_image_processor import Sam3Processor
    torch.set_num_threads(3)
    cv2.setNumThreads(1)
    paths=Path.home()/'.cache/huggingface/hub/models--facebook--sam3/snapshots'
    ckpt=next(p for p in sorted(paths.glob('*/sam3.pt')) if p.is_file())
    model=build_sam3_image_model(checkpoint_path=str(ckpt),load_from_HF=False)
    processor=Sam3Processor(model,confidence_threshold=.42)
    with torch.inference_mode(),torch.autocast('cuda',dtype=torch.bfloat16):
        for header in inp:
            prompt,w,h=json.loads(header)
            if w*h>1920*1080 or len(prompt)>80:raise ValueError()
            img=np.frombuffer(inp.read(w*h*3),np.uint8).reshape(h,w,3)
            t=time.monotonic()
            state=processor.set_image(Image.fromarray(cv2.cvtColor(img,cv2.COLOR_BGR2RGB)))
            pred=processor.set_text_prompt(prompt,state)
            scores=pred['scores'].flatten()
            ids=scores.argsort(descending=True)[:6]
            masks=pred['masks'][ids,0].cpu().numpy()
            values=scores[ids].float().tolist()
            ms=round((time.monotonic()-t)*1000)
            # Preserve separate instance masks even when objects overlap.
            packed=np.packbits(masks).tobytes()
            info=json.dumps([values,ms]).encode()
            out.write(struct.pack('<II',len(info),len(packed))+info+packed)
            out.flush()

if __name__=='__main__':main()

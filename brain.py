"""Runs on gpu-server. One SSH connection stays open, every line on stdin is a request to the local model.

in   {"id":1,"messages":[...],"schema":{...},"max":600}   or {"cancel":1}
out  {"id":1,"t":"text"} ...  {"id":1,"end":true}   or {"id":1,"end":true,"error":"..."}
"""
import json,sys,threading,urllib.request as u
URL='http://127.0.0.1:8145/v1/chat/completions'
lock=threading.Lock();dead=set()

def out(**d):
    with lock:sys.stdout.write(json.dumps(d,ensure_ascii=False)+'\n');sys.stdout.flush()

def answer(d):
    n=d['id'];error=None
    try:
        body=dict(model='Qwen4-35B-A3B-FP8',messages=d['messages'],temperature=d.get('temperature',.1),max_tokens=int(d.get('max',600)),
                  stream=True,chat_template_kwargs={'enable_thinking':False})
        if d.get('schema'):body['response_format']={'type':'json_schema','json_schema':{'name':'reply','schema':d['schema']}}
        with u.urlopen(u.Request(URL,json.dumps(body).encode(),{'Content-Type':'application/json'}),timeout=30) as r:
            for line in r:
                if n in dead:break
                if not line.startswith(b'data: {'):continue
                c=json.loads(line[6:]).get('choices')
                t=c and c[0]['delta'].get('content')
                if t:out(id=n,t=t)
    except Exception as exc:error=type(exc).__name__
    dead.discard(n)
    out(id=n,end=True,**({'error':error} if error else {}))

if __name__=='__main__':
    sys.stdin.reconfigure(encoding='utf8');sys.stdout.reconfigure(encoding='utf8')
    out(ready=True)
    for line in sys.stdin:
        try:d=json.loads(line)
        except ValueError:continue
        if 'cancel' in d:dead.add(d['cancel'])
        else:threading.Thread(target=answer,args=(d,),daemon=True).start()

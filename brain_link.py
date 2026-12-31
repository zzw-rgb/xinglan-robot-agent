"""Keeps one connection to the local model open, so that a decision starts within a round trip."""
import itertools,json,queue,subprocess as sp,sys,threading

class Brain:
    """ask() returns at once. on_text(piece) and on_end(error) arrive through post(fn, *args),
    which has to run them on the thread that owns the caller."""
    def __init__(self,command,post,flags=0):
        self.command=command;self.post=post;self.flags=flags;self.ids=itertools.count(1)
        self.calls={};self.proc=None;self.lock=threading.Lock();self.closed=False
    def open(self):
        """Start the connection ahead of the first question."""
        with self.lock:
            if self.closed or self.proc and self.proc.poll() is None:return self.proc
            p=self.proc=sp.Popen(self.command,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=self.flags)
            threading.Thread(target=self.read,args=(p,),daemon=True).start();return p
    def read(self,p):
        for line in p.stdout:
            try:d=json.loads(line)
            except ValueError:continue
            c=self.calls.get(d.get('id'))
            if not c:continue
            if 't' in d:self.post(c[0],d['t'])
            if d.get('end'):self.calls.pop(d['id'],None);self.post(c[1],d.get('error',''))
        for n,c in list(self.calls.items()):
            if c[2] is p and self.calls.pop(n,None):self.post(c[1],'连接断开')
    def ask(self,messages,schema,on_text,on_end,most=600):
        n=next(self.ids);p=self.open();self.calls[n]=(on_text,on_end,p)
        self.write(p,dict(id=n,messages=messages,schema=schema,max=most));return n
    def write(self,p,d):
        def go():
            try:
                with self.lock:p.stdin.write(json.dumps(d,ensure_ascii=False).encode()+b'\n');p.stdin.flush()
            except (OSError,ValueError,AttributeError):
                c=self.calls.pop(d.get('id'),None)
                if c:self.post(c[1],'连接断开')
        threading.Thread(target=go,daemon=True).start()
    def cancel(self,n):
        c=self.calls.pop(n,None)
        if c and c[2] and c[2].poll() is None:self.write(c[2],dict(cancel=n))
    def close(self):
        self.closed=True;self.calls.clear()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

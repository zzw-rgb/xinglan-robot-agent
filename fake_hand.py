"""Test only. A Franka Hand on 127.0.0.1:1338 that speaks the libfranka gripper protocol."""
import socket,struct,threading,time
HEAD=struct.Struct('<HII')

class Hand:
    def __init__(self,width=.08,block=0.,period=.1):
        self.width=width;self.block=block;self.goal=None;self.speed=.02;self.moves=[];self.stops=0
        self.lock=threading.RLock();self.closed=False;self.job=None;self.period=period
        self.s=socket.socket();self.s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        self.s.bind(('127.0.0.1',1338));self.s.listen(2)
        for f in (self.serve,self.run):threading.Thread(target=f,daemon=True).start()
    def close(self):
        self.closed=True
        try:self.s.shutdown(socket.SHUT_RDWR)   # wakes accept(), or the port stays taken
        except OSError:pass
        self.s.close()
    def reply(self,c,command,ident,status,tail=b''):
        c.sendall(HEAD.pack(command,ident,HEAD.size+2+len(tail))+struct.pack('<H',status)+tail)
    def end(self,status):
        if self.job:
            c,command,ident=self.job;self.job=None;self.goal=None
            try:self.reply(c,command,ident,status)
            except OSError:pass
    def run(self):
        last=time.monotonic()
        while not self.closed:
            time.sleep(.002);now=time.monotonic();dt=now-last;last=now
            with self.lock:
                if self.goal is None:continue
                d=self.goal-self.width;self.width+=max(-self.speed*dt,min(self.speed*dt,d))
                if d<0 and self.width<=self.block:self.width=self.block;self.end(2)
                elif abs(self.goal-self.width)<1e-6:self.end(0)
    def serve(self):
        while not self.closed:
            try:c,at=self.s.accept()
            except OSError:return
            threading.Thread(target=self.talk,args=(c,at),daemon=True).start()
    def state(self,c,at,port,alive):
        u=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);n=0
        while not (self.closed or alive.is_set()):
            n+=1;u.sendto(struct.pack('<Idd?H',n,self.width,.080984,False,30),(at[0],port));time.sleep(self.period)
        u.close()
    def talk(self,c,at):
        gone=threading.Event();f=c.makefile('rb')
        try:
            while True:
                raw=f.read(HEAD.size)
                if len(raw)<HEAD.size:break
                command,ident,size=HEAD.unpack(raw);body=f.read(size-HEAD.size)
                with self.lock:
                    if command==0:
                        _,port=struct.unpack('<HH',body);self.reply(c,0,ident,0,struct.pack('<H',3))
                        threading.Thread(target=self.state,args=(c,at,port,gone),daemon=True).start()
                    elif command==3:
                        self.goal,self.speed=struct.unpack('<dd',body);self.moves.append(self.goal);self.job=(c,command,ident)
                    elif command==4:
                        self.stops+=1;self.end(3);self.reply(c,4,ident,0)
                    else:self.reply(c,command,ident,1)
        except OSError:pass
        finally:
            gone.set()
            with self.lock:
                if self.job and self.job[0] is c:self.job=None;self.goal=None
            c.close()

"""Shared, SSH-transported application login. Never accepts passwords on argv."""
import hashlib,hmac,os,sys,time,math
from pathlib import Path

def derive(secret,salt):
    return hashlib.scrypt(secret,salt=salt,n=131072,r=8,p=1,dklen=32,maxmem=268435456)

def check(directory,secret):
    import fcntl
    if not 0<len(secret)<=512 or b'\n' in secret or b'\r' in secret:return 'NO'
    with (directory/'attempts').open('a+') as record:
        fcntl.flock(record,fcntl.LOCK_EX)
        record.seek(0)
        failures,until=map(float,(record.read(96) or '0 0').split())
        if until>time.time():return 'WAIT '+str(math.ceil(until-time.time()))
        path=directory/'verifier'
        if path.stat().st_mode&0o077 or path.is_symlink():return 'ERROR'
        salt,expected=map(bytes.fromhex,path.read_text().split())
        if len(salt)!=16 or len(expected)!=32:return 'ERROR'
        ok=hmac.compare_digest(derive(secret,salt),expected)
        failures=0 if ok else min(10,int(failures)+1)
        delay=0 if failures<5 else min(300,15*2**(failures-5))
        record.seek(0);record.truncate()
        record.write(f'{failures} {time.time()+delay if delay else 0}')
        return 'OK' if ok else 'WAIT '+str(delay) if delay else 'NO'

if __name__=='__main__':
    os.umask(0o077)
    try:
        packet=sys.stdin.buffer.read(514)
        result=check(Path.home()/'.local/share/rua-login',packet[:-1]) if packet.endswith(b'\n') else 'ERROR'
    except Exception:result='ERROR'
    print(result)
    sys.exit(0 if result=='OK' else 1)

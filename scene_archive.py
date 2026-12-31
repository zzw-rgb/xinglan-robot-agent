"""Opt-in, per-user local history. Never restores executable plans or live poses."""
import json,time
import numpy as np

class Archive:
    def __init__(self,prefs):
        self.prefs=prefs
        self.enabled=prefs.value('rememberSpace26',False,type=bool)
        self.tasks=[]
        self.refs={}
        if not self.enabled:return
        try:
            data=json.loads(prefs.value('spaceHistory26','{}'))
            for k,r in data.get('refs',{}).items():
                if len(k)>64 or not isinstance(r,list) or len(r)!=3:continue
                name,stamp,pts=r
                p=np.array(pts,float)
                if p.shape==(2,3) and np.isfinite(p).all() and isinstance(name,str) and isinstance(stamp,str):
                    self.refs[k]=(name[:36],stamp[:20],p)
            for item in data.get('tasks',[])[:20]:
                if isinstance(item,dict) and all(isinstance(item.get(k),str) for k in ('id','goal','result')):
                    self.tasks.append(dict(id=item['id'],goal=item['goal'],complete=item.get('complete') is True,
                                           simulation_only=True,result=item['result'],results=[item['result']],files=[]))
        except (TypeError,ValueError,KeyError,IndexError,AttributeError,OverflowError,RecursionError):
            self.tasks=[];self.refs={}
    def write(self,u):
        if not self.enabled:return
        refs={k:[name,t,pts.tolist()] for k,(name,t,pts) in list(u.multi.sight.space.memory.refs.items())[-30:]}
        tasks=[dict(id=str(r['id']),goal=r['goal'],complete=bool(r['complete']),result=r['result'])
               for r in u.sky.flow.history[:20]]
        self.prefs.setValue('spaceHistory26',json.dumps(dict(refs=refs,tasks=tasks),ensure_ascii=False))
        self.prefs.sync()
    def toggle(self,u):
        self.enabled=not self.enabled
        self.prefs.setValue('rememberSpace26',self.enabled)
        if self.enabled:
            self.write(u)
            msg='已开启跨次记忆。最多保存 30 项位置参考和 20 条任务摘要到本机，不保存画面。'
        else:
            self.prefs.remove('spaceHistory26');self.prefs.sync()
            msg='已关闭跨次记忆，清除了本机存档。本次会话仍保留。'
        u.multi.sight.say(msg if not self.prefs.status() else '本机设置写入失败，请检查权限。')

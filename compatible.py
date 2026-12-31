"""User-configured Chat Completions, credentials never reused across endpoints."""
import json,urllib.request as http,urllib.parse as url,urllib.error,threading,time
from qwen import QwenTalk
class NoRedirect(http.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def endpoint(s):
    s=s.strip().rstrip('/')
    parts=url.urlsplit(s)
    if not parts.hostname or parts.username!=None or parts.password!=None or parts.query or parts.fragment or '\\' in s or any(x.isspace() for x in s):
        raise ValueError('地址不能带账号、密钥、空格、问号参数或锚点。')
    if parts.scheme!='https' and not (parts.scheme=='http' and parts.hostname in ('localhost','127.0.0.1','::1')):
        raise ValueError('远程服务请使用 HTTPS。仅本机服务可用 HTTP。')
    if not parts.path:s+='/v1'
    return s if s.endswith('/chat/completions') else s+'/chat/completions'
def call(target,model,key,history,timeout=55):
    req=http.Request(endpoint(target),json.dumps(dict(model=model,messages=history,stream=False),ensure_ascii=False).encode('utf8'),{'Content-Type':'application/json','Accept':'application/json'})
    if key:req.add_header('Authorization','Bearer '+key)
    with http.build_opener(NoRedirect()).open(req,timeout=timeout) as r:
        data=json.loads(r.read(4000000))
    s=data['choices'][0]['message']['content']
    if not isinstance(s,str) or not s.strip():raise ValueError()
    return s.strip()
def failure(ex):
    if isinstance(ex,urllib.error.HTTPError):return '服务返回 HTTP '+str(ex.code)+'，请核对地址、模型名和独立密钥。'
    if isinstance(ex,(KeyError,TypeError,IndexError,ValueError)):return '返回格式不符合 Chat Completions，请检查模型与接口。'
    return '服务连接失败，请检查地址、网络和模型服务。'
class CompatibleTalk(QwenTalk):
    def __init__(self,ui,prompt,speech):
        super().__init__(prompt,speech)
        self.config=ui.external;self.available=True;self.share=ui.shareState
    def start(self):
        if self.speech:super().start()
        else:self.ready=True;self.send('ready','其他 API  ·  文字会话')
    def chat(self,n,text,image):
        def active():return n==self.serial and not self.stop.is_set()
        self.send('listen','等待其他 API 回复…')
        sys=self.prompt+' 用简短中文回答。你只有对话权限，不能执行桌面、机械臂或夹爪操作。不得猜测数据。'
        if self.share:sys+='本轮只读数据 '+self.state
        content=text if not image else [{'type':'text','text':text},{'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+image}}]
        try:
            ans=call(*self.config,[{'role':'system','content':sys}]+self.memory[-8:]+[{'role':'user','content':content}])
            if not active():return
            self.memory=(self.memory+[{'role':'user','content':text},{'role':'assistant','content':ans}])[-8:]
            self.send('answer',ans)
            if self.speech and active() and not getattr(self,'managedVoice',False):self.speak(n,ans)
        except Exception as ex:
            if active():self.send('err',failure(ex));self.send('listen','等待输入')

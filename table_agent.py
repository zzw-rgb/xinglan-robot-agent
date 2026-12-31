"""Model specifies relations on a copy of the table. No IO, tools or robot commands."""
import json, math, re
from collections import deque
from table_plan import Op, PLACES, COLORS, free

PROMPT="""你是虚拟桌面的目标规划器。读取当前场景和用户本轮意图，推理用户希望得到的状态，只返回一个紧凑JSON，不要代码框和解释。不生成轨迹或软件操作。
返回 {"goals":[状态,...]}。每项是同时达成的一组约束，只有用户要求先后或中间效果才分组。搬运顺序、临时占位和避障由本地求解器处理。对象ID是颜色单字。每组中未提到的物体保留原位。布局约束写成 {对象ID:目的地, ...}。
目的地语法：
- 字符串左、中、右表示指定区域。字符串颜色表示该杯本组开始前所在的桌面位置（交换时双方分别指向对方原位置）。
- {"on":支撑杯ID} 表示直接叠放并松爪，放到另一个杯子上面属于这种关系。没有“上面”的普通摆放不允许叠放。
- {"ref":参照杯ID,"delta":[dx,dy]} 表示相对组开始位置的毫米偏移。{"between":[ID,ID]} 为中点。
- [x,y] 表示你根据任务自行设计的任意桌面目标毫米坐标，可设计新的几何布局。左右按Y从小到大，前为X增大。横排无指定间距时用左中右区。指定间距请以[510,0]为中点给出三点数组。相对放置未给距离时按150毫米。
重要：只写需要移动的物体。参照物、底座、连线的两个端点必须停在原地，禁止把参照物移到左中右区。表示相对位置请优先使用 between、on 或 delta。左右描述物体身份时依据从左到右列表，不表示移动到区域。
其他独立状态可为 {"pick":ID} 仅拿起并保持，{"focus":ID} 仅锁定，{"hover":ID,"height":毫米,"radius":环绕半径毫米,"cw":true} 空爪悬停，默认高度150、半径0，要求环绕时默认半径35，{"home":true} 返回起点。
只有明确的虚拟物品任务才能返回goals。先结合场景识别指代、相对位置和限制，不能编造物品、改变明确数值或为了通过检查擅自更换目标。若无唯一目标只返回 {"ask":"一句澄清问题"}；无法完成或不是任务只返回 {"reason":"简短原因"}。
补充规则：唯一的上下文来自场景。最近提到的对象只用于化解代词，上一轮不是新任务。'交互'等动作不明确就问要怎样处理，不猜测；'交换它们的位置'指最近提到的两只。桌面中间那只按从左到右顺序取。'上方'悬停，'放在…上面'松爪。每个对象只写一次，键为单个汉字。
正多边形可用独立组 {"regular":[对象ID,...],"side":边长毫米}，默认200。取放和悬停不能合写在同一组。不可为通过检查忽略原要求。非物品操作（聊天、询问）只返回 {"pass":true}。"""

def snapshot(st,refs,source):
    ids=sorted((c for c in st.cups if c!=st.held),key=lambda c:st.cups[c][1])
    labels=dict(zip(('最左边','中间','最右边'),ids)) if len(set(st.cups[c][1] for c in ids))==3 else {}
    return dict(布局来源=source,从左到右=ids,方位指代=labels,最近提到的对象=refs,手持=st.held or None,选中=st.focus or None,
                cups={c:dict(xy=[round(x,2) for x in xy],on=st.on.get(c)) for c,xy in st.cups.items()},
                zones=PLACES,limits='300≤x≤690, -290≤y≤290, 距原点小于735, 不同桌面落点间距至少112mm')

def grounded(st,refs,source,text):
    """Resolve unique spatial descriptions against measured coordinates, before inference."""
    data=snapshot(st,refs,source)
    aliases=data['方位指代']
    instruction=text
    for label,c in aliases.items():
        instruction=re.sub(label+'(?:的)?(?:那|这)?(?:一)?(?:只|个|杯子?)',c+'杯',instruction)
    if len(refs)==2 and not re.search('三|3|全部|所有',text):
        instruction=re.sub('它们|他们|她们|这两只|那两只|这俩|那俩','杯和'.join(refs)+'杯',instruction)
    payload=dict(场景=data,本轮指令=instruction)
    if re.search('排|横|列',text):
        names=list(dict.fromkeys(re.findall('[红蓝绿]',text)))
        if len(names)==3:
            if re.search('从右(?:到|往|向)左',text):names.reverse()
            payload['指定顺序_从左到右']=names
        if re.search('间距|相隔|距离为',text):
            from table_words import distance
            d=distance(text)
            if d:
                data['zones']={'左':[510,-d],'中':[510,0],'右':[510,d]}
                payload['按间距计算的可用区域']=data['zones']
    return payload

def require(ok,why='请检查目标格式和对象 ID。'):
    if not ok:raise ValueError(why)

def number(x):
    require(type(x) in (int,float) and abs(x)<=2000,'需要有效的毫米数。')
    return float(x)

def point(p):
    require(type(p)==list and len(p)==2)
    return tuple(map(number,p))

def cup(c):
    require(type(c)==str and len(c)==1 and c in COLORS)
    return c

def unique(pairs):
    d=dict(pairs)
    require(len(d)==len(pairs),'同一组包含重复字段。')
    return d

def decode(raw):
    require(0<len(raw)<3500)
    d=json.loads(re.sub(r'^```(?:json)?\s*|\s*```$','',raw.strip()),object_pairs_hook=unique)
    require(type(d)==dict and len(d)==1)
    return d

def key(s):
    return (s.held,tuple((s.cups[c],s.on.get(c)) for c in COLORS))

def verify(st,goal):
    require(key(st.check())==key(goal),'结果与目标位置、支撑关系或手持状态不一致。')

def layout(st,group,zones=PLACES):
    goal=st.copy()
    for c,v in group.items():
        cup(c)
        if c==st.held:goal.held=''
        goal.on.pop(c,None)
        if type(v)==str:xy=tuple(zones[v]) if v in zones else st.cups[cup(v)]
        elif type(v)==list:xy=point(v)
        elif type(v)==dict and set(v)=={'on'}:
            if v['on'] is not None:goal.on[c]=cup(v['on'])
            continue
        elif type(v)==dict and set(v)=={'ref','delta'}:
            xy=tuple(a+b for a,b in zip(st.cups[cup(v['ref'])],point(v['delta'])))
        elif type(v)==dict and set(v)=={'between'}:
            pair=v['between'];require(type(pair)==list and len(pair)==2)
            xy=tuple((a+b)/2 for a,b in zip(*(st.cups[cup(k)] for k in pair)))
        else:raise ValueError('目的地字段无效。')
        goal.cups[c]=xy
    for c in goal.on:
        goal.bottom(c)
        k=c
        while k in goal.on:k=goal.on[k]
        goal.cups[c]=goal.cups[k]
    for c,v in group.items():
        if type(v)!=dict:continue
        anchors=v.get('between',[]) or [v.get('ref') or v.get('on')]
        for ref in anchors:
            if ref and ref!=c and ref in group and goal.cups[ref]!=st.cups[ref] and 'on' not in v:
                raise ValueError(ref+'杯是定位参照，不要移动参照杯。若需要先移动参照物，请分两组。')
    return goal.check()

def moves(start,goal):
    # Breadth first over legal top-down disassembly, staging and assembly.
    buffers=[(355.,0.),(355.,215.),(355.,-215.),(635.,0.),(615.,210.),(615.,-210.),(505.,0.)]
    seen={key(start)};queue=deque([(start,[])])
    while queue:
        st,path=queue.popleft()
        if key(st)==key(goal):return path
        if len(path)>=12:continue
        def settled(c):
            return (st.held!=c and st.cups[c]==goal.cups[c] and st.on.get(c)==goal.on.get(c)
                    and (c not in st.on or settled(st.on[c])))
        for c in st.cups:
            if (st.held and st.held!=c) or st.above(c) or settled(c):continue
            b=goal.on.get(c,'');xy=goal.cups[c];options=[]
            if b and settled(b) and not st.above(b):options.append(Op('stack',c,xy,support=b))
            if not b and free(st.cups,c,xy):options.append(Op('move',c,xy))
            if not options:
                dest=next((p for p in buffers if free(st.cups,'',p) and free(goal.cups,'',p)),None)
                if dest:options.append(Op('buffer',c,dest))
            for op in options:
                new=st.copy();new.held='';new.cups[c]=op.dest;new.on.pop(c,None)
                if op.support:new.on[c]=op.support
                k=key(new)
                if k not in seen:seen.add(k);queue.append((new,path+[op]))
    raise ValueError('无法同时满足支撑关系、桌面间距和单夹爪约束。')

def solve(start,doc,zones=PLACES):
    groups=doc.get('goals')
    require(type(groups)==list and 1<=len(groups)<=12)
    st=start.copy().check();ops=[]
    for g in groups:
        require(type(g)==dict and g)
        if len(g)==1 and next(iter(g)) in ('layout','布局约束','布局'):
            g=next(iter(g.values()));require(type(g)==dict and g and set(g)<=set(COLORS))
        if set(g)=={'home'}:
            require(g['home'] is True and not st.held);ops.append(Op('home',''));continue
        if set(g)=={'focus'}:
            require(len(groups)==1);st.focus=cup(g['focus']);continue
        if set(g)=={'pick'}:
            c=cup(g['pick']);require(not st.held and not st.above(c),'请先放下手持杯，或移走上层的杯子。')
            st.held=st.focus=c;st.on.pop(c,None);ops.append(Op('pick',c));continue
        if 'hover' in g:
            require(not st.held and set(g)<={'hover','height','radius','cw'} and type(g.get('cw',True))==bool)
            c=cup(g['hover']);st.focus=c
            ops.append(Op('hover',c,height=number(g.get('height',150)),radius=number(g.get('radius',0)),clockwise=g.get('cw',True)));continue
        if 'regular' in g:
            ids=g['regular'];side=number(g.get('side',200))
            require(set(g)<={'regular','side'} and type(ids)==list and len(ids)==3 and len(set(map(cup,ids)))==3 and side>=112)
            r=side/(2*math.sin(math.pi/len(ids)))
            g={c:[505+r*math.cos(math.tau*i/len(ids)),r*math.sin(math.tau*i/len(ids))] for i,c in enumerate(ids)}
        goal=layout(st,g,zones)
        part=moves(st,goal);ops.extend(part)
        if part:goal.focus=part[-1].cup
        st=goal
    require(len(ops)<=12,'超过单次仿真的 12 步上限。')
    return ops,st.check()

def validate_intent(text,refs,st,goal,doc):
    # Independent postconditions for common, easily confused relations.
    if re.search('然后|接着|最后|再把|再将|之后',text):return
    names=list(dict.fromkeys(re.findall('[红绿蓝]',text)))
    if re.search('当底|做底|作底|为底|垫底|打底',text) and names:
        b=names[0]
        if re.search(names[0]+'(?:色)?(?:的)?(?:杯子?)?(?:来)?(?:当底|做底|作底|为底|垫底|打底)',text):
            require(goal.cups[b]==st.cups[b] and goal.above(b),b+'杯作为底座应保留原位，只对上层杯子写 on。')
    if re.search('间距|相隔|距离为',text) and re.search('排|一行|横|列',text):
        from table_words import distance
        d=distance(text)
        pts=sorted(goal.cups.values(),key=lambda p:p[1])
        if d:
            require(all(abs(math.dist(a,b)-d)<1 for a,b in zip(pts,pts[1:])),
                    f'要求的间距是 {d:g} 毫米。使用坐标 [510,{-d:g}]、[510,0]、[510,{d:g}]。')
    if len(names)==3 and re.search('排|顺序',text) and not re.search('三角|纵向|前后|倒序|反过来',text):
        if re.search('从右(?:到|往|向)左',text):names.reverse()
        require(sorted(goal.cups,key=lambda c:goal.cups[c][1])==names,'左右次序不符，从左到右应为'+''.join(names))
    if not names and re.search('它们|他们|她们|这两|那两|这俩|那俩',text):names=refs
    if len(names)==2 and re.search('对调|调换|交换|互换|换位',text):
        a,b=names
        require(goal.cups[a]==st.cups[b] and goal.cups[b]==st.cups[a] and
                all(goal.cups[k]==st.cups[k] for k in COLORS if k not in names) and not goal.held,
                '交换的两个对象或落点有误，使用双方组前位置。')
    if '等边' in text or '正三角' in text:
        xy=list(goal.cups.values())
        edges=[math.dist(xy[i-1],xy[i]) for i in range(3)]
        require(max(edges)-min(edges)<1 and min(edges)>=112,'边长不相等，请使用 regular 约束。')
        if '边长' in text:
            from table_words import distance
            side=distance(text)
            require(not side or abs(side-edges[0])<1,'边长与指定长度不符。')
    if len(names)==2 and re.search('盖在|叠在|放到|放在',text) and re.search('当底|做底|打底|作底|为底',text):
        require(goal.on.get(names[1])==names[0],'请核对上下两只杯子的身份。')
    elif len(names)==2 and re.search('放到|放在|叠到|叠在',text) and re.search('杯子?(的)?(上面|上头|顶上|上)[。！! ]*$',text):
        require(goal.on.get(names[0])==names[1],'请使用 on 表达直接支撑关系。')

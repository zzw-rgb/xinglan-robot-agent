"""Nonmodal offline workspace. Data is read only from local batch folders."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PyQt5.QtWidgets import (QDialog,QWidget,QLabel,QVBoxLayout,QHBoxLayout,QPushButton,QComboBox,
    QCheckBox,QFileDialog,QSizePolicy,QApplication)
from PyQt5.QtCore import QStandardPaths,QTimer,QUrl
from PyQt5.QtGui import QDesktopServices
from art import *
from calibration_analysis import scan,summarize,Reject
from analysis_report import export,tint

def documents():
    root=QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    return Path(root)/'RUA' if root else None

class Plot(QWidget):
    def __init__(self,parent):
        super().__init__(parent)
        self.row=self.data=None
        self.setMinimumSize(680,350)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHints(p.Antialiasing|p.TextAntialiasing)
        s=min(self.width()/960,self.height()/510)
        extra=min(360,max(0,self.width()/s-960)) if self.row else 0
        p.translate((self.width()-s*(960+extra))/2,(self.height()-s*510)/2)
        p.scale(s,s)
        surface(p,1,1,563+extra,506)
        label(p,24,33,'桌面高度差',20,TXT,True)
        label(p,207+extra,33,'03 − 01     /     mm',14,C,True,True,w=330,align=Qt.AlignRight)
        row=self.row
        if not row:
            iris(p,278,190,79,0,BLUE)
            icon(p,'history',278,190,BLUE,28)
            mid(p,278,320,'选择一个批次或采集目录',19,TXT,True,w=430)
            mid(p,278,364,'仅分析已有文件，不连接相机或机械臂',15,MUT,w=470)
            label(p,596,79,'空间分析',25,TXT,True)
            label(p,596,133,'01、03    固定视角桌面比较',16,C,True)
            label(p,596,178,'02             腕部数据完整性检查',16,MUT)
            label(p,596,223,'FR3          姿态覆盖与指尖同点拟合',16,MUT)
            p.end();return
        d=self.data
        mid(p,40,79,'Y / X',13,MUT,True,True)
        pitch=79+extra/6
        for j,x in enumerate(d['grid_x_mm']):mid(p,68.5+(j+.5)*pitch,79,str(x),14,MUT,True,True)
        for i,values in enumerate(row['grid']):
            y=115+42*i
            mid(p,40,y,f"{d['grid_y_mm'][i]:+}",14,MUT,True,True)
            for j,val in enumerate(values):
                x=68.5+(j+.5)*pitch
                box(p,x-(pitch-5)/2,y-18,pitch-5,36,tint(val),None,6)
                mid(p,x,y,'—' if val is None else f'{val:+.1f}',16,DIM if val is None else TXT,True,True,w=pitch-5)
        label(p,25,455,f"共同覆盖  {row['cells']} / 48 格     ·     每格 100 × 100 mm",15,TXT,True,w=503)
        label(p,25,484,'橙色为正，蓝色为负，横线表示桌面点不足。',14,MUT,w=508)
        p.translate(extra,0)
        amber='#ffbd81'
        box(p,582,1,377,289,'#101e31','#2a435e',16)
        label(p,604,31,'参考点高度差',16,MUT,True)
        label(p,604,78,f"{row['probe_mm']:+.2f} mm",33,amber,True,True)
        label(p,604,113,'近似基座坐标    X 500    Y 0    mm',14,MUT)
        line(p,604,137,938,137,'#344760')
        for i,(k,v) in enumerate([('旧基准差值',f"{row['baseline_mm']:+.2f} mm"),
                                  ('相对旧基准变化',f"{row['change_mm']:+.2f} mm"),
                                  ('分区中位数',f"{row['median_mm']:+.2f} mm"),
                                  ('两平面夹角',f"{row['angle_deg']:.3f}°")]):
            y=163+i*33
            label(p,604,y,k,15,MUT)
            label(p,765,y,v,16,TXT,True,True,170,Qt.AlignRight)
        box(p,582,306,377,201,'#0f2430','#235058',16)
        t=d['tcp']
        label(p,604,335,'指尖 TCP     /     姿态覆盖',17,C,True)
        label(p,604,372,f"{len(d['batches'])} 批　 ·　 {t['distinct']} 个独立姿态",18,TXT,True,w=332)
        label(p,604,405,f"末端跨度   {d['max_shift_mm']:.2f} mm    /    {d['max_rotation_deg']:.2f}°",14,MUT,w=332)
        msg=t['status']
        if 'rms_mm' in t:msg=f"留一验证 RMS {t['rms_mm']:.3f} mm，最大 {t['max_mm']:.3f} mm。待独立测量。"
        elif t['distinct']<5:msg='同点拟合至少需要 5 个不同姿态。\n重复采集同一姿态只计一次。'
        p.setFont(font(14));p.setPen(QColor(amber))
        p.drawText(QRectF(604,427,331,66),Qt.TextWordWrap|Qt.AlignVCenter,msg)
        p.end()

class Analysis(QDialog):
    def __init__(self,parent):
        super().__init__(parent,Qt.Window|Qt.WindowCloseButtonHint|Qt.WindowMaximizeButtonHint)
        self.setWindowTitle('星澜　 /　 空间分析与指尖 TCP　 ·　 RUA 3.5')
        self.theme="""QDialog{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #102e46,stop:.44 #081425,stop:1 #151d38)} QLabel,QCheckBox{color:#bcd1e6;font-size:14px}
        QComboBox,QPushButton{border:1px solid #32526c;background:#112738;color:#e7f5ff;border-radius:8px;padding:8px 12px;font-size:14px}
        QPushButton:hover{background:#20515a} QPushButton#export{background:#64e6d6;color:#061b29;font-weight:bold}
        QPushButton:disabled,QPushButton#export:disabled{background:#102031;color:#7490a5}
        QComboBox QAbstractItemView{background:#112738;color:#e7f5ff;selection-background-color:#266467}"""
        self.setStyleSheet(self.theme)
        size=QApplication.primaryScreen().availableGeometry()
        self.resize(min(1020,size.width()-30),min(760,size.height()-55))
        layout=QVBoxLayout(self);layout.setContentsMargins(22,16,22,18);layout.setSpacing(11)
        top=QHBoxLayout();layout.addLayout(top)
        head=QLabel('空间分析');head.setStyleSheet('font-size:23px;color:#f2f7ff;font-weight:bold')
        top.addWidget(head)
        brand=QLabel('　 /　 OFFLINE　 ·　 3.5');brand.setStyleSheet('color:#68f4e2')
        top.addWidget(brand);top.addStretch()
        self.head=head;self.brand=brand
        self.choose=QPushButton('选择目录');self.choose.clicked.connect(self.browse);top.addWidget(self.choose)
        self.refresh=QPushButton('重新分析');self.refresh.clicked.connect(lambda:self.load(self.folder));top.addWidget(self.refresh)
        self.write=QPushButton('导出报告  ↗');self.write.setObjectName('export')
        self.write.clicked.connect(self.save);top.addWidget(self.write)
        self.combo=QComboBox();self.combo.setMinimumContentsLength(25)
        self.combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.combo.currentIndexChanged.connect(self.update_plot);layout.addWidget(self.combo)
        self.plot=Plot(self);layout.addWidget(self.plot,1)
        self.same=QCheckBox('确认全部有效批次使用同一指尖、同一开度、同一固定点，计算离线 TCP 拟合')
        self.same.clicked.connect(self.update_plot);layout.addWidget(self.same)
        self.note=QLabel();self.note.setWordWrap(True);self.note.setTextFormat(Qt.PlainText);layout.addWidget(self.note)
        foot=QLabel('只读分析  ·  不写入外参或 TCP，不用于真机执行。选择器切换热图，姿态统计和导出覆盖全部有效批次。')
        foot.setWordWrap(True);self.foot=foot;layout.addWidget(foot)
        self.timer=QTimer(self);self.timer.timeout.connect(self.poll)
        self.pool=ThreadPoolExecutor(max_workers=1)
        self.items=[];self.excluded=[];self.folder=None
        self.announce=None
        self.write.setEnabled(False);self.same.setEnabled(False)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if not hasattr(self,'foot'):return
        fs=round(max(14,min(23,self.height()/54,self.width()/76)))
        if fs==getattr(self,'text_size',0):return
        self.text_size=fs
        self.setStyleSheet(self.theme.replace('14px',f'{fs}px'))
        self.head.setStyleSheet(f'font-size:{round(fs*1.6)}px;color:#f2f7ff;font-weight:bold')
        self.foot.setStyleSheet(f'color:#ffcb91;font-size:{fs-1}px')
        self.layout().setSpacing(max(8,fs-3))
    def browse(self):
        folder=QFileDialog.getExistingDirectory(self,'选择含 samples.json 的批次或上级目录',str(self.folder or Path.home()))
        if folder:self.load(Path(folder))
    def feedback(self,msg):
        if self.announce and self.isVisible():self.announce(msg)
        self.announce=None
    def load(self,folder,announce=None):
        if self.timer.isActive():
            if announce:announce('空间分析正在读取上一批文件。')
            return
        self.announce=announce
        self.folder=folder
        self.items=[];self.excluded=[]
        self.same.setChecked(False);self.same.setEnabled(False)
        self.write.setEnabled(False);self.combo.clear();self.update_plot()
        self.note.setToolTip('')
        if not folder or not folder.is_dir():
            self.note.setText('本机暂无采集目录。可选择已有批次，或在标定采集页保存新样本。')
            self.feedback(self.note.text());return
        self.note.setText('正在复核数据包、时间与位姿…')
        self.choose.setEnabled(False);self.refresh.setEnabled(False)
        self.future=self.pool.submit(scan,folder)
        self.timer.start(60)
    def poll(self):
        if not self.future.done():return
        self.timer.stop();self.choose.setEnabled(True);self.refresh.setEnabled(True)
        try:self.items,self.excluded=self.future.result()
        except Reject as exc:self.note.setText(str(exc));self.feedback(self.note.text());return
        except Exception:self.note.setText('读取失败，请检查目录和文件权限。');self.feedback(self.note.text());return
        for r in self.items:
            self.combo.addItem(f"{r['created']}　 ·　 {r['name']}　 ·　 三路跨度 {r['span_ms']} ms")
        source='历史实测样本' if self.folder==BASE/'verification'/'3.4.2'/'samples' else '本地文件'
        msg=f'{source}　 ·　 有效 {len(self.items)} 批　 ·　 排除 {len(self.excluded)} 批'
        if self.excluded:msg+='　 ·　 '+self.excluded[0][1]
        self.note.setText(msg)
        self.note.setToolTip(str(self.folder)+'\n'+'\n'.join('  '.join(r) for r in self.excluded))
        self.update_plot()
        if self.items:
            lo,hi=self.plot.data['gap_range_mm']
            delta=f'{lo:+.2f}' if hi==lo else f'{lo:+.2f} 到 {hi:+.2f}'
            self.feedback(f"{source}共 {len(self.items)} 个有效批次，{self.plot.data['tcp']['distinct']} 个独立姿态。参考点高度差（03 减 01）为 {delta} 毫米。此结果仅供诊断。")
        else:self.feedback(msg)
    def update_plot(self,*_):
        i=self.combo.currentIndex()
        valid=0<=i<len(self.items)
        self.plot.row=self.items[i] if valid else None
        self.plot.data=summarize(self.items,self.same.isChecked()) if valid else None
        self.write.setEnabled(valid)
        self.same.setEnabled(valid and self.plot.data['tcp']['distinct']>=5 and self.plot.data['consistent_width'])
        self.plot.update()
    def save(self):
        if not self.items:return
        root=documents()
        if not root:self.note.setText('找不到文档目录。');return
        try:path=export(root/'analysis',self.items,self.excluded,self.same.isChecked())
        except Exception:self.note.setText('保存失败，请检查文档目录权限。');return
        self.note.setText('已保存至 '+str(path))
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path/'report.html')))

def show_analysis(u,folder=None,announce=None):
    if u.capturing:
        u.notify('本批仍在采集，请等待保存完成。');return
    dialog=getattr(u,'analysis_dialog',None)
    if dialog is None:
        dialog=u.analysis_dialog=Analysis(u)
    if folder is None:
        root=documents()
        folder=root/'calibration' if root else None
        sample=BASE/'verification'/'3.4.2'/'samples'
        if (not folder or not folder.is_dir()) and sample.is_dir():folder=sample
    dialog.show();dialog.raise_();dialog.activateWindow()
    dialog.load(folder,announce)

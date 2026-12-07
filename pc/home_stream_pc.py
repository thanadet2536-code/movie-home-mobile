#!/usr/bin/env python3
# HomeStream PC - GUI เลือกโฟลเดอร์ + เซิร์ฟเวอร์สตรีมไปมือถือ (Wi-Fi บ้าน)
# ต้องมี Python 3 บน Windows (ติ๊ก Add to PATH ตอนติดตั้ง)
import os, json, socket, mimetypes, threading, re
import tkinter as tk
from tkinter import filedialog, messagebox
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

VIDEO={'.mp4','.mkv','.webm','.mov','.avi','.m4v','.ts'}
AUDIO={'.mp3','.flac','.m4a','.ogg','.wav','.aac'}
ROOTS=[]; SERVER=None
CFG=os.path.join(os.path.dirname(os.path.abspath(__file__)),'folders.json')

def scan():
    items=[]
    for root in ROOTS:
        for dp,_,fns in os.walk(root):
            for fn in fns:
                ext=os.path.splitext(fn)[1].lower()
                if ext in VIDEO or ext in AUDIO:
                    p=os.path.join(dp,fn); base=os.path.splitext(p)[0]
                    subs=[base+e for e in ('.srt','.vtt') if os.path.exists(base+e)]
                    # ซับแบบ movie.th.srt / movie.en.srt
                    for f in fns:
                        if f.startswith(os.path.splitext(fn)[0]+'.') and f.lower().endswith(('.srt','.vtt')):
                            sp=os.path.join(dp,f)
                            if sp not in subs: subs.append(sp)
                    items.append({'name':fn,'path':p,'kind':'video' if ext in VIDEO else 'audio',
                        'size':os.path.getsize(p),'folder':os.path.relpath(dp,root),
                        'subs':[{'path':s,'label':os.path.basename(s)} for s in subs]})
    return sorted(items,key=lambda x:x['name'].lower())
def allowed(p):
    p=os.path.abspath(p)
    return any(p.startswith(os.path.abspath(r)+os.sep) for r in ROOTS)
def srt_to_vtt(text):
    text=text.replace('\r\n','\n')
    text=re.sub(r'(\d{2}:\d{2}:\d{2}),(\d{3})',r'\1.\2',text)
    return 'WEBVTT\n\n'+text
PAGE=open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'player.html'),encoding='utf-8').read() \
    if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)),'player.html')) else '<h1>HomeStream</h1>'
class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def send_bytes(self,b,ctype,code=200):
        self.send_response(code); self.send_header('Content-Type',ctype)
        self.send_header('Content-Length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u=urlparse(self.path); q=parse_qs(u.query)
        if u.path=='/': self.send_bytes(PAGE.encode(),'text/html; charset=utf-8')
        elif u.path=='/api/list':
            self.send_bytes(json.dumps(scan(),ensure_ascii=False).encode(),'application/json; charset=utf-8')
        elif u.path=='/subtitle':
            p=unquote(q.get('path',[''])[0])
            if not allowed(p) or not os.path.isfile(p): self.send_error(404); return
            raw=open(p,'rb').read()
            for enc in ('utf-8-sig','cp874','latin-1'):
                try: text=raw.decode(enc); break
                except UnicodeDecodeError: continue
            if p.lower().endswith('.srt'): text=srt_to_vtt(text)
            self.send_bytes(text.encode(),'text/vtt; charset=utf-8')
        elif u.path=='/stream':
            p=unquote(q.get('path',[''])[0])
            if not allowed(p) or not os.path.isfile(p): self.send_error(404); return
            size=os.path.getsize(p); start,end=0,size-1; rng=self.headers.get('Range')
            if rng and rng.startswith('bytes='):
                a,_,b=rng[6:].partition('-')
                if a: start=int(a)
                if b: end=min(int(b),size-1)
                if not a and b: start=max(0,size-int(b))
            self.send_response(206 if rng else 200)
            self.send_header('Content-Type',mimetypes.guess_type(p)[0] or 'application/octet-stream')
            self.send_header('Accept-Ranges','bytes')
            self.send_header('Content-Length',str(end-start+1))
            if rng: self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            self.end_headers()
            with open(p,'rb') as f:
                f.seek(start); left=end-start+1
                while left>0:
                    c=f.read(min(262144,left))
                    if not c: break
                    try: self.wfile.write(c)
                    except (BrokenPipeError,ConnectionResetError): break
                    left-=len(c)
        else: self.send_error(404)

def local_ip():
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    try: s.connect(('8.8.8.8',80)); return s.getsockname()[0]
    except OSError: return '127.0.0.1'

class App(tk.Tk):
    def __init__(self):
        super().__init__(); self.title('HomeStream'); self.geometry('560x480')
        tk.Label(self,text='โฟลเดอร์หนัง / เพลง',font=('',14,'bold')).pack(anchor='w',padx=14,pady=10)
        self.listbox=tk.Listbox(self,height=10); self.listbox.pack(fill='both',expand=True,padx=14)
        row=tk.Frame(self); row.pack(pady=10)
        tk.Button(row,text='➕ เลือกโฟลเดอร์',command=self.add).pack(side='left',padx=4)
        tk.Button(row,text='ลบออก',command=self.remove).pack(side='left',padx=4)
        self.btn=tk.Button(self,text='▶ เริ่มแชร์ไปมือถือ',font=('',14,'bold'),command=self.toggle)
        self.btn.pack(pady=6)
        self.status=tk.Label(self,text='ยังไม่ได้เริ่ม',fg='#555'); self.status.pack(pady=6)
        if os.path.exists(CFG):
            for r in json.load(open(CFG,encoding='utf-8')): self._add(r)
    def _add(self,p):
        if p not in ROOTS: ROOTS.append(p); self.listbox.insert('end',p)
    def add(self):
        p=filedialog.askdirectory(title='เลือกโฟลเดอร์หนัง/เพลง')
        if p: self._add(p); self.save()
    def remove(self):
        sel=self.listbox.curselection()
        if sel: ROOTS.pop(sel[0]); self.listbox.delete(sel[0]); self.save()
    def save(self): json.dump(ROOTS,open(CFG,'w',encoding='utf-8'),ensure_ascii=False)
    def toggle(self):
        global SERVER
        if SERVER:
            SERVER.shutdown(); SERVER=None
            self.btn.config(text='▶ เริ่มแชร์ไปมือถือ'); self.status.config(text='หยุดแล้ว'); return
        if not ROOTS: messagebox.showwarning('HomeStream','เลือกโฟลเดอร์ก่อนครับ'); return
        SERVER=ThreadingHTTPServer(('0.0.0.0',8765),H)
        threading.Thread(target=SERVER.serve_forever,daemon=True).start()
        self.btn.config(text='⏹ หยุดแชร์')
        self.status.config(text=f'เปิดในแอปมือถือ / เบราว์เซอร์: http://{local_ip()}:8765\n(มือถือต้องอยู่ Wi-Fi บ้านเดียวกัน)',fg='green')

if __name__=='__main__':
    App().mainloop()

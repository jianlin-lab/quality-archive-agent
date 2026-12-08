from __future__ import annotations
import argparse
import base64
import json
import mimetypes
import os
import queue
import secrets
import socket
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse,parse_qs
from core import Store
from reports import archive_json,word_report,csv_report,package_archive

RESOURCE=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))
TOKEN=secrets.token_urlsafe(24)
JOBS=queue.Queue()
STORE=None

def worker():
    while True:
        did=JOBS.get()
        try: STORE.process(did)
        except Exception: pass
        finally:JOBS.task_done()

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def respond(self,data,status=200,mime='application/json',filename=None):
        if mime=='application/json':data=json.dumps(data,ensure_ascii=False).encode('utf-8')
        self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        if filename:self.send_header('Content-Disposition','attachment; filename="'+filename+'"')
        self.end_headers();self.wfile.write(data)
    def do_GET(self):
        try:
            parsed=urlparse(self.path);path=parsed.path;q=parse_qs(parsed.query)
            if path=='/':return self.respond((RESOURCE/'web/index.html').read_bytes().replace(b'__TOKEN__',TOKEN.encode()),mime='text/html; charset=utf-8')
            if path=='/api/state':return self.respond({'documents':STORE.list(),'model':STORE.agent.health(),'template':STORE.template(),'data_dir':str(STORE.root),'token':TOKEN})
            if path=='/api/document':return self.respond(STORE.get(q['id'][0]))
            if path=='/api/file':
                target=(STORE.root/q['path'][0]).resolve()
                if not target.is_relative_to(STORE.root.resolve()) or not target.is_file():raise ValueError('文件不存在')
                return self.respond(target.read_bytes(),mime=mimetypes.guess_type(target)[0] or 'application/octet-stream')
            if path=='/api/export':
                fmt=q.get('format',['docx'])[0];did=q.get('id',[''])[0];d=STORE.get(did) if did else None; rows=[d] if d else STORE.list()
                if fmt=='json':data=json.dumps(archive_json(d) if d else [archive_json(STORE.get(r['id'])) for r in rows],ensure_ascii=False,indent=2).encode();mime='application/json; charset=utf-8'
                elif fmt=='docx':data=word_report(rows,d);mime='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
                elif fmt=='csv':data=csv_report(rows);mime='text/csv; charset=utf-8'
                elif fmt=='zip' and d:data=package_archive(STORE,d);mime='application/zip'
                else:raise ValueError('不支持的导出格式')
                return self.respond(data,mime=mime,filename='quality-archive.'+fmt)
            return self.respond({'error':'路径不存在'},404)
        except (ValueError,KeyError) as e:self.respond({'error':str(e)},400)
        except Exception as e:self.respond({'error':'请求失败：'+str(e)[:250]},500)
    def do_POST(self):
        try:
            if self.headers.get('X-Quality-Token')!=TOKEN: return self.respond({'error':'本地会话校验失败，请刷新页面'},403)
            n=int(self.headers.get('Content-Length',0))
            if not 0<n<=36*1024*1024:raise ValueError('请求过大或为空')
            d=json.loads(self.rfile.read(n));path=urlparse(self.path).path
            if path=='/api/upload':
                data=base64.b64decode(d['data'],validate=True);r=STORE.add(d['name'],data)
                if not r['duplicate']:JOBS.put(r['id'])
                return self.respond(r)
            if path=='/api/demo':
                result=[]
                for file in sorted((RESOURCE/'samples').glob('*.png')):
                    r=STORE.add(file.name,file.read_bytes());result.append(r)
                    if not r['duplicate']:JOBS.put(r['id'])
                return self.respond(result)
            if path=='/api/retry':
                item=STORE.get(d['id'])
                if item['status']!='failed':raise ValueError('只有失败档案可以重新解析')
                JOBS.put(d['id']);return self.respond({'queued':True})
            if path=='/api/review':return self.respond(STORE.review(d['id'],d['fields'],d['version'],d.get('confirmed',False),d.get('archive',False)))
            if path=='/api/crop':
                STORE.slice(d['id'],int(d['page']),d['kind'],d['rect']);return self.respond(STORE.get(d['id']))
            if path=='/api/remove-asset':
                STORE.delete_asset(d['id'],d['asset_id']);return self.respond(STORE.get(d['id']))
            if path=='/api/query':return self.respond(STORE.query(d['question']))
            if path=='/api/template':STORE.set_template(d);return self.respond(STORE.template())
            return self.respond({'error':'路径不存在'},404)
        except (ValueError,KeyError,TypeError) as e:self.respond({'error':str(e)},400)
        except Exception as e:self.respond({'error':'处理失败：'+str(e)[:250]},500)

def launch(url):
    edge=Path(os.environ.get('PROGRAMFILES(X86)','C:/Program Files (x86)'))/'Microsoft/Edge/Application/msedge.exe'
    if os.name=='nt' and edge.exists():subprocess.Popen([str(edge),'--app='+url,'--window-size=1450,940'])
    else:webbrowser.open(url)

def main():
    global STORE
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=18882);p.add_argument('--data-dir');p.add_argument('--no-browser',action='store_true');p.add_argument('--model',default='qwen3.5:9b');p.add_argument('--ollama',default='http://127.0.0.1:11434');a=p.parse_args()
    host=urlparse(a.ollama).hostname
    if host not in ['localhost','127.0.0.1','::1']:raise SystemExit('本版本大模型仅支持本机Ollama地址')
    directory=a.data_dir or str(Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'QualityArchiveAgent')
    STORE=Store(RESOURCE,directory,a.model,a.ollama)
    server=None
    for port in [a.port,0]:
        try:server=ThreadingHTTPServer(('127.0.0.1',port),Handler);break
        except OSError:pass
    if not server:raise SystemExit('无法启动本机客户端')
    threading.Thread(target=worker,daemon=True).start()
    # Resume durable queued jobs following a clean shutdown.
    for d in STORE.list():
        if d['status']=='queued':JOBS.put(d['id'])
    url='http://127.0.0.1:'+str(server.server_port)
    print('质量档案数字化分析查询智能体\n'+url+'\n档案存储：'+directory,flush=True)
    if not a.no_browser:threading.Timer(0.8,lambda:launch(url)).start()
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=='__main__':main()

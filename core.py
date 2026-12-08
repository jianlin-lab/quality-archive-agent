from __future__ import annotations
import hashlib
import io
import json
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, date
from pathlib import Path
from PIL import Image, ImageOps
from agent import Agent, FIELDS, FILTERS

Image.MAX_IMAGE_PIXELS=40_000_000
SUPPORTED={'.png','.jpg','.jpeg','.tif','.tiff','.bmp','.pdf'}
OCR_LOCK=threading.Lock()
OCR_ENGINE=None

def now(): return datetime.now().astimezone().isoformat(timespec='seconds')
def compact(s): return re.sub(r'\s+','',str(s)).replace('：',':')
def dumps(x): return json.dumps(x,ensure_ascii=False)
def digest(data): return hashlib.sha256(data).hexdigest()

DEFAULT_TEMPLATE={'name':'出货检验报告示例V1','regions':[
    {'kind':'signature','page':'last','rect':[0.10,0.73,0.48,0.89]},
    {'kind':'seal','page':'last','rect':[0.62,0.72,0.94,0.92]}]}

def validate_fields(fields):
    warnings=[]
    for k in FIELDS:
        if not isinstance(fields.get(k),str) or len(fields[k])>160: raise ValueError('字段格式错误：'+k)
    for k in ['batch_number','inspector','inspection_date','conclusion']:
        if not fields[k].strip(): warnings.append('缺少必填字段：'+k)
    if fields['inspection_date']:
        try: date.fromisoformat(fields['inspection_date'])
        except ValueError: warnings.append('检验日期应为有效的YYYY-MM-DD')
    if fields['conclusion'] not in ['合格','不合格','待判定','']: warnings.append('结论不属于允许值')
    if fields['defect_rate']:
        m=re.fullmatch(r'(\d+(?:\.\d+)?)%',fields['defect_rate'])
        if not m or not 0<=float(m[1])<=100: warnings.append('缺陷率应为0%至100%的百分数')
    return warnings

def validate_template(template):
    if not isinstance(template,dict) or not isinstance(template.get('name'),str) or len(template['name'])>100: raise ValueError('模板名称错误')
    regs=template.get('regions')
    if not isinstance(regs,list) or len(regs)>20: raise ValueError('切片区域最多20个')
    for r in regs:
        if r.get('kind') not in ['signature','seal']: raise ValueError('区域类型必须是signature或seal')
        if r.get('page') not in ['last','all'] and (type(r.get('page')) is not int or r['page']<1): raise ValueError('页码必须为last、all或正整数')
        check_rect(r.get('rect'))
    return template

def check_rect(rect):
    if not isinstance(rect,list) or len(rect)!=4 or any(type(x) not in (float,int) for x in rect): raise ValueError('区域必须是4个归一化坐标')
    x1,y1,x2,y2=rect
    if not 0<=x1<x2<=1 or not 0<=y1<y2<=1 or x2-x1<0.01 or y2-y1<0.01: raise ValueError('区域超出页面或过小')
    return rect

def render_pages(data, suffix):
    if suffix=='.pdf':
        import fitz
        doc=fitz.open(stream=data,filetype='pdf')
        if doc.is_encrypted: raise ValueError('请先解除PDF密码')
        if len(doc)>30: raise ValueError('每份报告最多30页')
        for p in doc:
            scale=min(2.0,2200/max(p.rect.width,p.rect.height))
            pix=p.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
            yield Image.open(io.BytesIO(pix.tobytes('png'))).convert('RGB')
        doc.close()
    else:
        im=Image.open(io.BytesIO(data))
        n=getattr(im,'n_frames',1)
        if n>30: raise ValueError('TIFF最多30页')
        for i in range(n):
            im.seek(i)
            page=ImageOps.exif_transpose(im.copy()).convert('RGB')
            if max(page.size)>2600: page.thumbnail((2600,2600))
            yield page

def ocr(image):
    global OCR_ENGINE
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR
    with OCR_LOCK:
        if OCR_ENGINE is None: OCR_ENGINE=RapidOCR()
        result,_=OCR_ENGINE(np.array(image))
    return [{'box':[[float(a),float(b)] for a,b in box], 'text':str(text),'confidence':float(score)} for box,text,score in (result or [])]

class Store:
    def __init__(self,resource,data_dir,model='qwen3.5:9b',base='http://127.0.0.1:11434'):
        self.resource=Path(resource); self.root=Path(data_dir); self.root.mkdir(parents=True,exist_ok=True)
        self.db=self.root/'quality.sqlite3'; self.agent=Agent(resource,model,base)
        with self.connect() as c: c.executescript((self.resource/'schema.sql').read_text('utf-8'))
        with self.connect() as c:
            c.execute("UPDATE documents SET status='failed',warnings_json=? WHERE status='processing'",(dumps(['上次处理中断，请点击重新解析']),))
        self.template_path=self.root/'template.json'; self.queue_lock=threading.Lock()
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.db,timeout=30); c.row_factory=sqlite3.Row
        try:
            c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA journal_mode=WAL')
            with c: yield c
        finally:c.close()
    def template(self):
        return json.loads(self.template_path.read_text('utf-8')) if self.template_path.exists() else DEFAULT_TEMPLATE
    def set_template(self,template):
        validate_template(template); self.template_path.write_text(dumps(template),'utf-8')
    def add(self,filename,data):
        filename=Path(filename.replace('\\','/')).name
        ext=Path(filename).suffix.lower()
        if ext not in SUPPORTED: raise ValueError('支持PDF、PNG、JPG、BMP、TIFF')
        if not data or len(data)>25*1024*1024: raise ValueError('单份文件需在0至25MB之间')
        sha=digest(data)
        with self.connect() as c:
            previous=c.execute('SELECT id FROM documents WHERE sha256=?',(sha,)).fetchone()
            if previous: return {'id':previous['id'],'duplicate':True}
            did=uuid.uuid4().hex; folder=self.root/did; folder.mkdir()
            (folder/('original'+ext)).write_bytes(data)
            c.execute('INSERT INTO documents(id,filename,sha256,status,created_at) VALUES(?,?,?,?,?)',(did,filename,sha,'queued',now()))
        return {'id':did,'duplicate':False}
    def trace(self,did,stage,tool,detail):
        with self.connect() as c:
            row=c.execute('SELECT trace_json FROM documents WHERE id=?',(did,)).fetchone(); t=json.loads(row[0]);t.append({'time':now(),'stage':stage,'tool':tool,'detail':detail})
            c.execute('UPDATE documents SET trace_json=? WHERE id=?',(dumps(t),did))
    def get(self,did):
        with self.connect() as c:
            row=c.execute('SELECT * FROM documents WHERE id=?',(did,)).fetchone()
            if not row: raise ValueError('档案不存在')
            d=dict(row)
            for k in ['ocr','extraction','warnings','trace']: d[k]=json.loads(d.pop(k+'_json'))
            d['pages']=[dict(x) for x in c.execute('SELECT * FROM pages WHERE document_id=? ORDER BY page_number',(did,))]
            d['assets']=[dict(x) for x in c.execute('SELECT * FROM assets WHERE document_id=? ORDER BY created_at,id',(did,))]
            for a in d['assets']: a['rect']=json.loads(a.pop('rect_json'))
            d['audits']=[dict(x) for x in c.execute('SELECT * FROM audit_log WHERE document_id=? ORDER BY id',(did,))]
        return d
    def list(self):
        with self.connect() as c:
            return [dict(r) for r in c.execute('SELECT id,filename,status,batch_number,inspector,inspection_date,defect_rate,conclusion,model,elapsed,version,created_at FROM documents ORDER BY created_at DESC')]
    def slice(self,did,page_num,kind,rect,method='manual'):
        if kind not in ['signature','seal']: raise ValueError('切片类型错误')
        check_rect(rect)
        with self.connect() as c:
            doc=c.execute('SELECT status FROM documents WHERE id=?',(did,)).fetchone()
            if not doc: raise ValueError('档案不存在')
            if doc[0]=='archived': raise ValueError('已归档档案需先进入复核状态')
            row=c.execute('SELECT * FROM pages WHERE document_id=? AND page_number=?',(did,page_num)).fetchone()
            if not row: raise ValueError('页面不存在')
            image=Image.open(self.root/row['path']);w,h=image.size
            box=(int(rect[0]*w),int(rect[1]*h),int(rect[2]*w+0.999),int(rect[3]*h+0.999))
            aid=uuid.uuid4().hex; relative=f'{did}/assets/{kind}-{aid}.png'; dest=self.root/relative;dest.parent.mkdir(exist_ok=True)
            image.crop(box).save(dest);image.close()
            c.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)',(aid,did,page_num,kind,relative,dumps(rect),method,digest(dest.read_bytes()),now()))
            c.execute('UPDATE documents SET assets_confirmed=0,version=version+1 WHERE id=?',(did,))
            c.execute('INSERT INTO audit_log(document_id,action,before_json,after_json,created_at) VALUES(?,?,?,?,?)',(did,'crop_asset','{}',dumps({'id':aid,'page':page_num,'kind':kind,'rect':rect}),now()))
        return aid
    def delete_asset(self,did,aid):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM assets WHERE document_id=? AND id=?',(did,aid)).fetchone()
            status=c.execute('SELECT status FROM documents WHERE id=?',(did,)).fetchone()
            if not row or not status or status[0]=='archived': raise ValueError('仅待复核档案可移除切片关联')
            c.execute('DELETE FROM assets WHERE id=?',(aid,));c.execute('UPDATE documents SET assets_confirmed=0,version=version+1 WHERE id=?',(did,))
            c.execute('INSERT INTO audit_log(document_id,action,before_json,after_json,created_at) VALUES(?,?,?,?,?)',(did,'remove_asset_reference',dumps(dict(row)),'{}',now()))
        # Preserve the physical crop and original for provenance.
    def process(self,did):
        with self.queue_lock:
            t=time.perf_counter()
            with self.connect() as c:
                doc=c.execute('SELECT * FROM documents WHERE id=?',(did,)).fetchone()
                if not doc or doc['status'] not in ['queued','failed']: raise ValueError('该档案当前不能解析')
                c.execute("UPDATE documents SET status='processing',trace_json='[]' WHERE id=?",(did,))
            try:
                folder=self.root/did; source=next(folder.glob('original.*'));lines=[]
                self.trace(did,'感知','read_scanner_document',doc['filename'])
                pages=list(render_pages(source.read_bytes(),source.suffix))
                if not pages: raise ValueError('文件没有可读取页面')
                with self.connect() as c:
                    c.execute('DELETE FROM pages WHERE document_id=?',(did,));c.execute('DELETE FROM assets WHERE document_id=?',(did,))
                template=self.template()
                for i,im in enumerate(pages,1):
                    relative=f'{did}/page-{i}.png';im.save(self.root/relative)
                    with self.connect() as c: c.execute('INSERT INTO pages(document_id,page_number,path,width,height) VALUES(?,?,?,?,?)',(did,i,relative,im.width,im.height))
                    found=ocr(im)
                    for l in found: l['page']=i;lines.append(l)
                    self.trace(did,'感知','ocr',f'第{i}页，{len(found)}行')
                    for r in template['regions']:
                        if r['page']=='all' or r['page']==i or (r['page']=='last' and i==len(pages)):
                            self.slice(did,i,r['kind'],r['rect'],'template:'+template['name'])
                with self.connect() as c: c.execute('UPDATE documents SET ocr_json=? WHERE id=?',(dumps(lines),did))
                self.trace(did,'思考','crop_regions',f'按模板生成独立切片；需逐页人工确认，模板={template["name"]}')
                if not lines: raise ValueError('未识别到文字，请检查扫描方向和清晰度')
                extraction,usage=self.agent.extract(lines)
                if extraction.get('agent_action')!='extract_and_archive': raise ValueError('模型行动类型错误')
                fields=extraction['fields'];evidence=extraction['evidence'];warnings=list(extraction['warnings'])
                # Drop every nonempty field whose claimed OCR evidence cannot substantiate its value.
                for key in FIELDS:
                    value=fields.get(key,'');ids=evidence.get(key,[])
                    if not isinstance(value,str) or not isinstance(ids,list): raise ValueError('模型字段格式错误')
                    texts=[lines[n-1]['text'] for n in ids if type(n) is int and 1<=n<=len(lines)]
                    v=compact(value)
                    normalization=lambda x: compact(x).replace('年','-').replace('月','-').replace('日','')
                    if value and not any(v in compact(s) or normalization(value) in normalization(s) for s in texts):
                        warnings.append('无有效原文证据，已清空：'+key); fields[key]=''
                warnings.extend(validate_fields(fields))
                if any(l['confidence']<0.85 for l in lines): warnings.append('存在低置信度OCR行，请对照原图核对')
                warnings.append('所有签名和印章切片均需对照原页确认；本系统不认定原件真伪')
                extraction['usage']=usage
                self.trace(did,'思考','llm_extract',dumps(usage))
                with self.connect() as c:
                    c.execute('UPDATE documents SET '+','.join(k+'=?' for k in FIELDS)+",status='waiting_review',model=?,extraction_json=?,warnings_json=?,elapsed=?,version=version+1 WHERE id=?",
                              tuple(fields[k] for k in FIELDS)+(usage['model'],dumps(extraction),dumps(warnings),time.perf_counter()-t,did))
                self.trace(did,'行动','save_review_draft','结构化草稿、OCR行证据、原页和切片已关联存储，等待复核')
            except Exception as e:
                with self.connect() as c: c.execute("UPDATE documents SET status='failed',warnings_json=?,elapsed=? WHERE id=?",(dumps([str(e)]),time.perf_counter()-t,did))
                self.trace(did,'行动','stop_on_error',str(e)[:500])
    def review(self,did,fields,version,confirmed,archive):
        fields={k:str(fields.get(k,'')).strip() for k in FIELDS};warnings=validate_fields(fields)
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM documents WHERE id=?',(did,)).fetchone()
            if not row or row['status'] not in ['waiting_review','archived']: raise ValueError('档案尚未生成复核草稿')
            if row['version']!=version: raise ValueError('档案已更新，请重新打开后复核')
            assets=list(c.execute('SELECT kind FROM assets WHERE document_id=?',(did,)))
            if archive and (warnings or not confirmed or not assets): raise ValueError('归档前请补齐有效字段、切片并确认所有页的签名印章区域')
            before={k:row[k] for k in FIELDS};after={**fields,'assets_confirmed':bool(confirmed),'status':'archived' if archive else 'waiting_review'}
            c.execute('UPDATE documents SET '+','.join(k+'=?' for k in FIELDS)+',status=?,assets_confirmed=?,version=version+1,warnings_json=? WHERE id=?',tuple(fields[k] for k in FIELDS)+(after['status'],int(bool(confirmed)),dumps(warnings),did))
            c.execute('INSERT INTO audit_log(document_id,action,before_json,after_json,created_at) VALUES(?,?,?,?,?)',(did,'archive' if archive else 'review_save',dumps(before),dumps(after),now()))
        self.trace(did,'行动','database_inserted_successfully' if archive else 'save_review',dumps(after))
        return self.get(did)
    def query(self,question):
        if not isinstance(question,str) or not 1<=len(question.strip())<=1000: raise ValueError('问题需在1至1000字以内')
        plan,usage=self.agent.plan(question)
        if plan.get('action') not in ['search_archives','quality_summary']: raise ValueError('不允许的查询工具')
        filters=plan['filters']
        if set(filters)!=set(FILTERS) or any(not isinstance(v,str) or len(v)>160 for v in filters.values()): raise ValueError('查询过滤器格式错误')
        if plan['unsupported']: return {'question':question,'plan':plan,'usage':usage,'answer':'本次条件未执行：'+plan['unsupported'],'rows':[]}
        if filters['conclusion'] not in ['','合格','不合格','待判定'] or filters['status'] not in ['','archived','waiting_review']: raise ValueError('查询过滤值错误')
        for k in ['date_from','date_to']:
            if filters[k]: date.fromisoformat(filters[k])
        if filters['date_from'] and filters['date_to'] and filters['date_from']>filters['date_to']: raise ValueError('日期起止顺序错误')
        where=["status IN ('archived','waiting_review')"];params=[]
        for k in ['batch_number','inspector']:
            if filters[k]: where.append(k+' LIKE ? ESCAPE \'\\\'');params.append('%'+filters[k].replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%')
        for k in ['conclusion','status']:
            if filters[k]:where.append(k+'=?');params.append(filters[k])
        for k,op in [('date_from','>='),('date_to','<=')]:
            if filters[k]:where.append('inspection_date'+op+'?');params.append(filters[k])
        clause=' AND '.join(where)
        with self.connect() as c:
            rows=[dict(r) for r in c.execute('SELECT id,filename,batch_number,inspector,inspection_date,defect_rate,conclusion,status FROM documents WHERE '+clause+' ORDER BY inspection_date DESC,id LIMIT 100',params)]
            total=c.execute('SELECT COUNT(*) FROM documents WHERE '+clause,params).fetchone()[0]
            counts={r[0]:r[1] for r in c.execute('SELECT conclusion,COUNT(*) FROM documents WHERE '+clause+' GROUP BY conclusion',params)}
        good=counts.get('合格',0);bad=counts.get('不合格',0);assessed=good+bad
        answer=f'找到{total}份档案。合格{good}份，不合格{bad}份，未判定{total-assessed}份。'
        if assessed:answer+=f'按已判定档案计算的合格率为{good/assessed*100:.1f}%。'
        else:answer+='没有已判定档案，合格率不计算。'
        if total>100:answer+='列表展示前100条；统计覆盖全部匹配记录。'
        result={'question':question,'plan':plan,'usage':usage,'answer':answer,'total':total,'counts':counts,'rows':rows,'trace':[
            {'stage':'思考','tool':'llm_select_tool','detail':plan['reason']}, {'stage':'行动','tool':plan['action'],'detail':dumps(filters)},
            {'stage':'行动','tool':'parameterized_sql','detail':'只读工具由程序生成参数化SQL；统计和档案ID可追溯'}]}
        with self.connect() as c:c.execute('INSERT INTO queries VALUES(?,?,?,?,?,?)',(uuid.uuid4().hex,question,dumps(plan),dumps(result),usage['model'],now()))
        return result

import csv
import io
import json
from zipfile import ZipFile, ZIP_DEFLATED
from docx import Document
from docx.shared import Pt
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

LABELS={'document_type':'报告类型','batch_number':'批次编号','inspector':'检验员','inspection_date':'检验日期','defect_rate':'缺陷率','conclusion':'检验结论','status':'状态'}

def archive_json(d):
    return {'agent_action':'extract_and_archive','document_type':d['document_type'],'batch_number':d['batch_number'],
      'structured_data':{k:d[k] for k in ['inspector','inspection_date','defect_rate','conclusion']},
      'image_assets':{k:[{'path':a['path'],'page':a['page_number'],'rect':a['rect'],'sha256':a['sha256']} for a in d['assets'] if a['kind']==kind]
                       for k,kind in [('signature_img','signature'),('seal_img','seal')]},
      'status':'database_inserted_successfully' if d['status']=='archived' else d['status'],'source_sha256':d['sha256'],
      'model':d['model'],'evidence':d['extraction'].get('evidence',{}),'ocr':d['ocr'],'trace':d['trace'],'audits':d['audits']}

def word_report(rows,detail=None):
    doc=Document();style=doc.styles['Normal'];style.font.name='宋体';style.font.size=Pt(11)
    style.element.rPr.rFonts.set(qn('w:eastAsia'),'宋体')
    doc.add_heading('质量档案分析汇总',0)
    doc.add_paragraph('本报告由质量档案数字化分析查询智能体生成。统计基于当前已保存的档案，待复核记录与正式归档记录分别标识。')
    total=len(rows);good=sum(r['conclusion']=='合格' for r in rows);bad=sum(r['conclusion']=='不合格' for r in rows)
    doc.add_paragraph(f'档案总数 {total}  合格 {good}  不合格 {bad}  未判定 {total-good-bad}')
    doc.add_paragraph('档案合格率 '+(f'{good/(good+bad)*100:.1f}%' if good+bad else '无已判定档案，不计算')+'；该比例不代表产品件数合格率。')
    t=doc.add_table(rows=1,cols=6);t.style='Table Grid'
    for c,v in zip(t.rows[0].cells,['批次','检验员','日期','缺陷率','结论','状态']):c.text=v
    for r in rows:
        for c,k in zip(t.add_row().cells,['batch_number','inspector','inspection_date','defect_rate','conclusion','status']):c.text=str(r[k])
    if detail:
        doc.add_heading('原始证据与关联切片',1)
        doc.add_paragraph('文件：'+detail['filename']+'\nSHA-256：'+detail['sha256']+'\n模型：'+detail['model'])
        for a in detail['assets']:
            doc.add_paragraph(f"{a['kind']} 第{a['page_number']}页 {a['path']}\n坐标 {a['rect']} SHA-256 {a['sha256']}")
        doc.add_heading('处理轨迹',1)
        for s in detail['trace']:doc.add_paragraph(s['stage']+' / '+s['tool']+'：'+s['detail'])
    out=io.BytesIO();doc.save(out);return out.getvalue()

def csv_report(rows):
    s=io.StringIO();w=csv.writer(s);keys=list(LABELS);w.writerow(list(LABELS.values()))
    for r in rows:
        values=[]
        for k in keys:
            v=str(r.get(k,''))
            if v.startswith(('=','+','-','@','\t','\r')):v="'"+v
            values.append(v)
        w.writerow(values)
    return s.getvalue().encode('utf-8-sig')

def package_archive(store,d):
    out=io.BytesIO()
    with ZipFile(out,'w',ZIP_DEFLATED) as z:
        z.writestr('档案.json',json.dumps(archive_json(d),ensure_ascii=False,indent=2))
        z.writestr('档案汇总.docx',word_report([d],d))
        for p in (store.root/d['id']).rglob('*'):
            if p.is_file():z.write(p,p.relative_to(store.root).as_posix())
    return out.getvalue()

"""Ollama structured-output agent. LLM failure is explicit; no rule-based impersonation."""
import json
import os
import urllib.request
from pathlib import Path

FIELDS = ['document_type','batch_number','inspector','inspection_date','defect_rate','conclusion']
FILTERS = ['batch_number','inspector','conclusion','date_from','date_to','status']

def object_schema(properties):
    return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}

STRING = {'type':'string'}
EXTRACT_SCHEMA = object_schema({
    'agent_action':{'type':'string','enum':['extract_and_archive']},
    'fields':object_schema({k:STRING for k in FIELDS}),
    'evidence':object_schema({k:{'type':'array','items':{'type':'integer'}} for k in FIELDS}),
    'warnings':{'type':'array','items':STRING}
})
QUERY_SCHEMA = object_schema({
    'action':{'type':'string','enum':['search_archives','quality_summary']},
    'filters':object_schema({k:STRING for k in FILTERS}), 'reason':STRING,'unsupported':STRING
})

class ModelError(ValueError): pass

class Agent:
    def __init__(self, resource, model='qwen3.5:9b', base='http://127.0.0.1:11434'):
        self.resource, self.model, self.base = Path(resource), model, base.rstrip('/')
    def health(self):
        try:
            with urllib.request.urlopen(self.base+'/api/tags',timeout=3) as r: data=json.load(r)
            models=[x['name'] for x in data.get('models',[])]
            return {'ok': self.model in models,'model':self.model,'models':models,'host':self.base}
        except Exception:
            return {'ok':False,'model':self.model,'models':[],'host':self.base,'error':'Ollama未启动，请先安装并启动本地模型服务'}
    def call(self, prompt, data, schema):
        system=(self.resource/'prompts'/prompt).read_text('utf-8')
        payload={'model':self.model,'messages':[{'role':'system','content':system+'\nJSON Schema:'+json.dumps(schema,ensure_ascii=False)},
                {'role':'user','content':json.dumps(data,ensure_ascii=False)}],
                'format':schema,'stream':False,'think':False,'options':{'temperature':0,'num_ctx':8192,'num_predict':1800},'keep_alive':'10m'}
        try:
            request=urllib.request.Request(self.base+'/api/chat',json.dumps(payload).encode('utf-8'),{'Content-Type':'application/json'})
            with urllib.request.urlopen(request,timeout=240) as r: answer=json.load(r)
            result=json.loads(answer['message']['content'])
            if set(result)!=set(schema['properties']): raise ValueError('模型返回字段不完整')
            return result, {'model':answer.get('model',self.model),'duration_seconds':answer.get('total_duration',0)/1e9,
                            'input_tokens':answer.get('prompt_eval_count',0),'output_tokens':answer.get('eval_count',0)}
        except Exception as e:
            raise ModelError('本地大模型调用失败；请检查Ollama、模型名称与内存。'+str(e)[:180]) from e
    def extract(self, lines):
        if len(lines)>260: raise ValueError('OCR超过260行，请拆分报告后导入，避免截断证据')
        return self.call('extract.txt',{'ocr_lines':[{'line':i+1,'page':l['page'],'text':l['text']} for i,l in enumerate(lines)]}, EXTRACT_SCHEMA)
    def plan(self, question): return self.call('query.txt',{'question':question}, QUERY_SCHEMA)

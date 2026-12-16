import hashlib
import json
import logging
import os
import time
import threading
from datetime import datetime, timezone
from pathlib import Path
from .config import REPORTS, PIPELINE_VERSION, ensure_dirs

_LOGGER_LOCK=threading.Lock()

def now():
 return datetime.now(timezone.utc).isoformat()

def read_json(path, default=None):
 path = Path(path)
 return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else default

def write_json(path, value):
 path = Path(path)
 path.parent.mkdir(parents=True, exist_ok=True)
 temp = path.with_suffix(path.suffix+'.tmp')
 temp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
 os.replace(temp,path)

def fingerprint(paths, extra=''):
 h=hashlib.sha256((PIPELINE_VERSION+extra).encode())
 for path in sorted(map(Path,paths)):
  if path.exists():
   stat=path.stat()
   h.update(f'{path.name}:{stat.st_size}:{stat.st_mtime_ns}'.encode())
 return h.hexdigest()

def logger():
 ensure_dirs()
 log=logging.getLogger('minas')
 with _LOGGER_LOCK:
  if not log.handlers:
   log.setLevel(logging.INFO)
   log.propagate=False
   formatter=logging.Formatter('%(asctime)s %(levelname)s %(message)s')
   for handler in (logging.StreamHandler(),logging.FileHandler(REPORTS/'processing.log',encoding='utf-8')):
    handler.setFormatter(formatter)
    log.addHandler(handler)
 return log

class Progress:
 def __init__(self, area, tasks):
  self.start=time.time()
  self.area=area
  self.tasks=tasks
  self.completed=0
  self.update('Iniciando')
 def update(self, message, completed=None, **fields):
  if completed is not None: self.completed=completed
  elapsed=time.time()-self.start
  value={'updated_at':now(),'area':self.area,'scope':'pilot' if self.area=='pilot' else 'all_47_sheets',
   'message':message,'completed_tasks':self.completed,'total_tasks':self.tasks,
   'percent':round(self.completed/self.tasks*100,1) if self.tasks and self.area!='pilot' else None,
   'pilot_percent':round(self.completed/self.tasks*100,1) if self.tasks and self.area=='pilot' else None,
   'elapsed_seconds':round(elapsed,1),'eta_seconds':0 if self.completed==self.tasks else None,**fields}
  write_json(REPORTS/'progress.json',value)
  logger().info('[%s/%s] %s',self.completed,self.tasks,message)

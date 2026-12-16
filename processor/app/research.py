"""Retain official metadata, including vertical references, alongside raw sources."""
import re
import requests
from .config import RAW, REPORTS
from .state import write_json, now

def metadata():
 records={
  'ortho_2025':'b70520e4-3931-43fc-8a3b-dfdd954ab26b',
  'mds_2025':'0d6843fa-c142-4450-8a78-45365ffaa288',
  'mdt_2018':'09dde7cd-94a4-4e43-b1d7-a2d647b167a2',
  'tls':'fb14eba7-269f-4867-8575-d8b5bcab51d6',
 }
 result={}
 folder=RAW/'metadata'; folder.mkdir(exist_ok=True,parents=True)
 for key,identifier in records.items():
  url=f'https://visualizador.ide.uy/geonetwork/srv/api/records/{identifier}/formatters/xml'
  try:
   response=requests.get(url,timeout=45); response.raise_for_status()
   (folder/f'{key}.xml').write_text(response.text,encoding='utf-8')
   text=re.sub('<[^>]+>',' ',response.text)
   text=re.sub(r'\s+',' ',text)
   matches=[text[max(0,m.start()-170):m.end()+250] for m in re.finditer(r'EGM|5382|altura|vertical|resoluci[oó]n',text,re.I)]
   result[key]={'url':url,'status':response.status_code,'reference_excerpts':matches}
  except requests.RequestException as error: result[key]={'url':url,'error':str(error)}
 write_json(REPORTS/'source-metadata.json',{'checked_at':now(),'records':result})
 print(result)

if __name__=='__main__': metadata()

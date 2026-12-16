import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from app.download import fetch, checksum
from app.state import write_json, read_json

DATA=bytes(range(256))*100

@pytest.fixture
def server():
 calls=[]
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args): pass
  def do_HEAD(self):
   self.send_response(200); self.send_header('Content-Length',str(len(DATA))); self.send_header('ETag','"v1"'); self.end_headers()
  def do_GET(self):
   start=int(self.headers.get('Range','bytes=0-')[6:-1]); calls.append(start)
   if start>=len(DATA): self.send_error(416); return
   self.send_response(206 if start else 200)
   self.send_header('Content-Length',str(len(DATA)-start))
   if start: self.send_header('Content-Range',f'bytes {start}-{len(DATA)-1}/{len(DATA)}')
   self.end_headers(); self.wfile.write(DATA[start:])
 http=ThreadingHTTPServer(('127.0.0.1',0),Handler)
 thread=threading.Thread(target=http.serve_forever,daemon=True); thread.start()
 yield f'http://127.0.0.1:{http.server_port}/source.tif',calls
 http.shutdown(); http.server_close(); thread.join()

def test_resumes_partial_and_reuses_valid_download(tmp_path,server):
 url,calls=server; path=tmp_path/'source.tif'; partial=path.with_suffix('.tif.part')
 partial.write_bytes(DATA[:7000]); write_json(partial.with_suffix('.resume.json'),{'etag':'"v1"','url':url,'size':len(DATA)})
 fetch(url,path)
 assert path.read_bytes()==DATA and calls==[7000]
 assert read_json(path.with_suffix('.tif.http.json'))['sha256']==checksum(path)
 fetch(url,path)
 assert calls==[7000]

def test_final_byte_interruption_promotes_without_invalid_range(tmp_path,server):
 url,calls=server; path=tmp_path/'source.tif'; partial=path.with_suffix('.tif.part')
 partial.write_bytes(DATA); write_json(partial.with_suffix('.resume.json'),{'etag':'"v1"','url':url,'size':len(DATA)})
 fetch(url,path)
 assert path.read_bytes()==DATA and calls==[]

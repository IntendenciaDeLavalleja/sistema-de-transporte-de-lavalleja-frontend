import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from app.tiff_overview import extract_overview

def test_repacked_lzw_overview_preserves_actual_elevation_samples(tmp_path):
 path=tmp_path/'source.tif'
 values=np.random.default_rng(3).normal(130,5,(320,256)).astype('float32')
 with rasterio.open(path,'w',driver='GTiff',height=320,width=256,count=1,dtype='float32',crs='EPSG:5382',transform=from_origin(0,32,.1,.1),compress='lzw',predictor=3) as dst:
  dst.write(values,1); dst.build_overviews([2,4,8,16],Resampling.average)
 original=path.read_bytes()
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args): pass
  def do_GET(self):
   start,end=map(int,self.headers['Range'][6:].split('-')); end=min(end,len(original)-1)
   data=original[start:end+1]
   self.send_response(206); self.send_header('Content-Length',str(len(data))); self.send_header('Content-Range',f'bytes {start}-{end}/{len(original)}'); self.end_headers(); self.wfile.write(data)
 server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
 thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
 try: encoded,stats=extract_overview(f'http://127.0.0.1:{server.server_port}/source.tif',2)
 finally: server.shutdown(); server.server_close(); thread.join()
 with rasterio.open(path,overview_level=2) as source: expected=source.read(1)
 with rasterio.io.MemoryFile(encoded) as memory:
  with memory.open() as reconstructed: actual=reconstructed.read(1)
 assert np.array_equal(actual,expected)
 assert stats['http_range_requests']<12
 assert len(encoded)<len(original)/10

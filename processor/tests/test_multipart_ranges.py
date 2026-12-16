import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from app.tiff_overview import RangeReader

def test_server_coalescing_adjacent_ranges_preserves_each_requested_strip():
 data=bytes(range(256))*4
 class Handler(BaseHTTPRequestHandler):
  def log_message(self,*args): pass
  def do_GET(self):
   boundary='tiff-overview-test'
   parts=[]
   # A real HTTP server may merge adjacent ranges, as the IDE does at the final rows.
   for start,end in [(100,174),(500,579)]:
    parts.append(f'--{boundary}\r\nContent-Type: image/tiff\r\nContent-Range: bytes {start}-{end}/{len(data)}\r\n\r\n'.encode()+data[start:end+1]+b'\r\n')
   body=b''.join(parts)+f'--{boundary}--\r\n'.encode()
   self.send_response(206); self.send_header('Content-Type',f'multipart/byteranges; boundary={boundary}'); self.send_header('Content-Length',str(len(body))); self.end_headers(); self.wfile.write(body)
 server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
 thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
 reader=RangeReader(f'http://127.0.0.1:{server.server_port}/source.tif')
 try: values=reader.fetch_ranges([(100,50),(150,25),(500,80)])
 finally: reader.close(); server.shutdown(); server.server_close(); thread.join()
 assert values==[data[100:150],data[150:175],data[500:580]]
 assert reader.requests==1

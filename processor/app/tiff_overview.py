"""Batch compressed TIFF overview strips with multipart HTTP byte ranges.

The IDE TIFFs are classic TIFF, one grayscale band, LZW strips. Repack the
chosen IFD with relocated offsets; GDAL remains responsible for decompression.
No pixel values or georeferencing are invented.
"""
import struct
import requests
from email import policy
from email.parser import BytesParser
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from .download import HEADERS

TYPE_BYTES={1:1,2:1,3:2,4:4,5:8,6:1,7:1,8:2,9:4,10:8,11:4,12:8,13:4}
KEEP={254,256,257,258,259,262,266,273,277,278,279,284,317,320,322,323,324,325,338,339}

class RangeReader:
 def __init__(self,url):
  self.url=url; self.size=None; self.cache={}; self.transferred=0; self.requests=0; self.etag=None
  self.session=requests.Session()
  self.session.mount('https://',HTTPAdapter(max_retries=Retry(total=3,backoff_factor=1,status_forcelist=[429,500,502,503,504])))
 def fetch(self,start,length):
  if self.size: length=min(length,self.size-start)
  with self.session.get(self.url,headers={**HEADERS,'Range':f'bytes={start}-{start+length-1}','Accept-Encoding':'identity'},stream=True,timeout=(25,120)) as response:
   response.raise_for_status()
   if self.etag and response.headers.get('ETag')!=self.etag: raise ValueError('TIFF changed during range extraction')
   self.etag=response.headers.get('ETag')
   if response.status_code!=206: raise ValueError('Source must support HTTP Range')
   content_range=response.headers.get('Content-Range','')
   if not content_range.startswith(f'bytes {start}-'): raise ValueError('Invalid TIFF range response')
   self.size=int(content_range.split('/')[-1])
   data=response.content
   if len(data)!=length and start+len(data)!=self.size: raise ValueError('Truncated TIFF byte range')
   self.transferred+=len(data); self.requests+=1
   return data
 def read(self,start,length):
  if not length: return b''
  chunk=65536; result=bytearray(); cursor=start
  while cursor<start+length:
   block=cursor//chunk*chunk
   if block not in self.cache: self.cache[block]=self.fetch(block,chunk)
   data=self.cache[block]; offset=cursor-block
   count=min(start+length-cursor,len(data)-offset)
   if count<=0: raise ValueError('TIFF pointer exceeds file size')
   result.extend(data[offset:offset+count]); cursor+=count
  return bytes(result)
 def close(self): self.session.close()
 def fetch_ranges(self,ranges):
  """The IDE supports multipart byte ranges; batch scanlines into a few requests."""
  result={}
  for offset in range(0,len(ranges),96):
   batch=ranges[offset:offset+96]
   if len(batch)==1:
    start,length=batch[0]; result[start]=self.fetch(start,length); continue
   header='bytes='+','.join(f'{start}-{start+length-1}' for start,length in batch)
   with self.session.get(self.url,headers={**HEADERS,'Range':header,'Accept-Encoding':'identity'},stream=True,timeout=(25,120)) as response:
    response.raise_for_status()
    if self.etag and response.headers.get('ETag')!=self.etag: raise ValueError('TIFF changed during multipart extraction')
    content_type=response.headers.get('Content-Type','')
    if response.status_code!=206 or 'multipart/byteranges' not in content_type:
     raise ValueError('Multipart byte ranges unsupported; use the native resumable downloader')
    body=response.content; self.transferred+=len(body); self.requests+=1
    message=BytesParser(policy=policy.default).parsebytes(f'Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n'.encode()+body)
    parts=[]
    for part in message.iter_parts():
     bounds=part['Content-Range'].split()[1].split('/')[0]
     start,end=map(int,bounds.split('-')); data=part.get_payload(decode=True)
     if len(data)!=end-start+1: raise ValueError('Invalid multipart range length')
     parts.append((start,end+1,data))
   for start,length in batch:
    part=next(((begin,data) for begin,end,data in parts if begin<=start and end>=start+length),None)
    if part is None: raise ValueError(f'Missing compressed TIFF strip {start}:{length}')
    begin,data=part
    result[start]=data[start-begin:start-begin+length]
  return [result[start] for start,_length in ranges]

def extract_overview(url,index):
 reader=RangeReader(url)
 try:
  header=reader.read(0,8)
  endian='<' if header[:2]==b'II' else '>' if header[:2]==b'MM' else None
  if endian is None or struct.unpack(endian+'H',header[2:4])[0]!=42: raise ValueError('Expected a classic TIFF; use native downloading for other formats')
  offset=struct.unpack(endian+'I',header[4:8])[0]
  entries=[]
  for page in range(index+2):
   if not offset: raise ValueError('Requested overview IFD does not exist')
   count=struct.unpack(endian+'H',reader.read(offset,2))[0]
   if count>4096: raise ValueError('Invalid TIFF directory')
   directory=reader.read(offset+2,count*12+4)
   entries=[]
   for i in range(count):
    raw=directory[i*12:(i+1)*12]
    tag,kind,n=struct.unpack(endian+'HHI',raw[:8])
    size=TYPE_BYTES.get(kind,0)*n
    if tag not in KEEP: continue
    if size>8_000_000 or not size: raise ValueError('Invalid TIFF tag size')
    payload=raw[8:8+size] if size<=4 else reader.read(struct.unpack(endian+'I',raw[8:12])[0],size)
    entries.append([tag,kind,n,payload])
   offset=struct.unpack(endian+'I',directory[-4:])[0]
  tags={entry[0]:entry for entry in entries}
  def integers(tag):
   _tag,kind,n,payload=tags[tag]
   if kind not in (3,4): raise ValueError('Unsupported TIFF offset type')
   return list(struct.unpack(endian+('H' if kind==3 else 'I')*n,payload))
  offsets_tag=273 if 273 in tags else 324
  counts_tag=279 if 279 in tags else 325
  offsets=integers(offsets_tag); lengths=integers(counts_tag)
  if len(offsets)!=len(lengths) or not lengths: raise ValueError('Invalid compressed strip table')
  if sum(lengths)>64_000_000: raise ValueError('Overview exceeds the 64 MB decoding budget')
  if len(offsets)>32:
   encoded=b''.join(reader.fetch_ranges(list(zip(offsets,lengths))))
  else:
   start=min(offsets); end=max(o+n for o,n in zip(offsets,lengths))
   if end-start>96_000_000: raise ValueError('Overview span too large')
   span=reader.fetch(start,end-start)
   encoded=b''.join(span[o-start:o-start+n] for o,n in zip(offsets,lengths))
  # Re-encode the selected IFD as a small standalone TIFF, keeping its exact compressed strips.
  tags[offsets_tag][1]=4
  tags[offsets_tag][3]=b'\0'*(4*len(offsets))
  if 254 in tags: tags[254][1:]=[4,1,struct.pack(endian+'I',0)]
  directory_end=8+2+len(entries)*12+4
  payload_end=directory_end
  for tag,kind,n,payload in entries:
   if len(payload)>4: payload_end=(payload_end+3)//4*4+len(payload)
  data_start=(payload_end+3)//4*4
  relative=[]; accumulated=0
  for length in lengths: relative.append(accumulated); accumulated+=length
  tags[offsets_tag][3]=struct.pack(endian+'I'*len(offsets),*(data_start+o for o in relative))
  output=bytearray(data_start)
  output[:8]=header[:4]+struct.pack(endian+'I',8)
  struct.pack_into(endian+'H',output,8,len(entries))
  cursor=directory_end
  for i,(tag,kind,n,payload) in enumerate(entries):
   position=10+i*12
   struct.pack_into(endian+'HHI',output,position,tag,kind,n)
   if len(payload)<=4: output[position+8:position+12]=payload.ljust(4,b'\0')
   else:
    cursor=(cursor+3)//4*4
    struct.pack_into(endian+'I',output,position+8,cursor)
    output[cursor:cursor+len(payload)]=payload; cursor+=len(payload)
  output.extend(encoded)
  return bytes(output),{'http_range_requests':reader.requests,'http_bytes_received':reader.transferred,'source_size_bytes':reader.size,'source_etag':reader.etag,'overview_index':index,'compressed_strips':len(offsets)}
 finally: reader.close()

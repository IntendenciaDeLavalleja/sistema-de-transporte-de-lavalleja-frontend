import requests
from xml.etree import ElementTree as ET
from .config import RAW

if __name__=='__main__':
 url='https://mapas.ide.uy/geoserver-vectorial/ideuy/wcs'
 response=requests.get(url,params={'service':'WCS','request':'GetCapabilities','version':'2.0.1'},timeout=90)
 response.raise_for_status()
 path=RAW/'metadata/wcs-capabilities.xml'; path.write_bytes(response.content)
 root=ET.fromstring(response.content)
 identifiers=[element.text for element in root.iter() if element.tag.endswith('CoverageId')]
 print({'status':response.status_code,'coverage_count':len(identifiers),'minas':[identifier for identifier in identifiers if 'minas' in identifier.lower()], 'bytes':len(response.content)})

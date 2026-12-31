import re,html,sys;sys.path.insert(0,'scraper')
from news_feed import get
for u in open('urls.txt').read().split():
    try:
        r=get(u).decode('utf-8','ignore'); m=re.search(r'<meta[^>]+og:image["\'][^>]*content="([^"]+)|<meta[^>]+content="([^"]+)"[^>]+og:image["\']',r); print(u,'\n   ',html.unescape(m.group(1) or m.group(2)) if m else None)
    except Exception as e: print(u,'ERR',e)

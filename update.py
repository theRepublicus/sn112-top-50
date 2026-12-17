"""Rank SN112 candidates at a single finalized block. Python 3, standard library."""
from pathlib import Path
from datetime import datetime, timezone
from analysis112 import analyze
import time, json, hashlib, csv
from urllib.request import Request, urlopen
from io import BytesIO

site = Path('public')
site.mkdir(exist_ok=True)
registry = json.loads(Path('categories.json').read_text())
cache = Path('candidates.json')
url = 'https://taosis.com/api/backend/markets/holders/112?limit=100'

def fetch(endpoint, body=None):
    headers = {'Accept':'application/json','User-Agent':'SN112-holder-dashboard/1.0'}
    if body is not None:
        headers['Content-Type']='application/json'
        body=json.dumps(body).encode()
    with urlopen(Request(endpoint, data=body, headers=headers),timeout=35) as r:
        return json.load(r)

def rpc(method,*params):
    for attempt in range(6):
        try:
            endpoint = ['https://lite.chain.opentensor.ai','https://archive.chain.opentensor.ai','https://bittensor-finney.api.onfinality.io/public'][attempt%3]
            result=fetch(endpoint, dict(jsonrpc='2.0',id=1,method=method,params=params))
            if result.get('result') is None:
                raise RuntimeError(str(result.get('error'))[:120])
            return result['result']
        except Exception as exc:
            print(method, exc, flush=True)
            if attempt==5: raise
            time.sleep(2+attempt)

def pk(s):
 n=0
 for c in s:n=n*58+'123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'.index(c)
 b=n.to_bytes(35,'big')
 assert b[-2:]==hashlib.blake2b(b'SS58PRE'+b[:-2]).digest()[:2],s
 return b[1:-2]

def candidates():
    for i in range(3):
        try:
            data=fetch(url)
            assert data['netuid']==112
            records={r['coldkey']:[role for role in r.get('roles',[]) if role in ('owner','validator','miner','escrow')] for r in data['top']}
            assert len(records)==100
            for addr in records: pk(addr)
            return {'as_of':data['as_of'],'roles':records},False
        except Exception as err:
            print('Candidate refresh',err)
            time.sleep(3)
    print('::warning::Using last successful holder candidate list')
    return json.loads(cache.read_text()),True

snapshot,fallback=candidates()
src=snapshot['roles']
keys={pk(k):k for k in list(registry)+list(src)}
h=rpc('chain_getFinalizedHead')
def dec(x):return int.from_bytes(bytes.fromhex(x[2:]),'little')
ts=dec(rpc('state_getStorage','0xf0c365c3cf59d671eb72da0e7a4113c49f1f0515f462cdcf84e0f1d6045dfcbb',h))
height=int(rpc('chain_getHeader',h)['number'],16)
assert abs(ts/1000-time.time())<1800
price=dec(rpc('state_call','SwapRuntimeApi_current_alpha_price','0x7000',h))
assert price>0
def read(n):
 b=f.read(n);assert len(b)==n;return int.from_bytes(b,'little')
def compact():
 a=read(1);m=a%4
 return read(4+(a>>2)) if m==3 else (a+read((1<<m)-1)*256)>>2

out={}
for i in range(0,len(keys),15):
 part=list(keys)[i:i+15]
 data=bytes([4*len(part)])+b''.join(part)+bytes.fromhex('01047000')
 raw=rpc('state_call','StakeInfoRuntimeApi_get_stake_availability_for_coldkeys','0x'+data.hex(),h)
 f=BytesIO(bytes.fromhex(raw[2:]))
 for _ in range(compact()):
  addr=keys[f.read(32)]
  out[addr]=[0,0,0]
  for j in range(compact()):
   assert read(2)==112
   out[addr]=[compact() for _ in range(3)]
 assert not f.read()

 time.sleep(1)
assert set(out)==set(keys.values())
stamp=datetime.fromtimestamp(ts/1000,timezone.utc)
rows=[]
for k,(v,l,u) in sorted(out.items(),key=lambda x:(-x[1][0],x[0])):
    if not v: break
    assert l+u==v
    category,alias=registry.get(k,('Not reviewed',''))
    notes=[role.capitalize() for role in src.get(k,[]) if role!='owner']
    if alias: notes.append('THOR wallet')
    if l: notes.append(f'{100*l/v:.1f}% locked')
    rows.append(dict(rank=len(rows)+1,escrow="escrow" in src.get(k,[]),alias=alias,coldkey=k,category=category,alpha=v/1e9,
        locked_alpha=l/1e9,available_alpha=u/1e9,tao_value=v*price/1e18,annotation=' · '.join(notes) or '—'))
assert len(rows)>=50
analysis=analyze(rpc,fetch,h,rows,price)
analysis['watch']=[r for r in rows if r['outside']]
analysis['count']=len(rows)
rows=rows[:50]
total=sum(r['alpha'] for r in rows)
for r in rows:
    r.update(top50_pct=100*r['alpha']/total,block=height,utc=stamp.isoformat())
for r in analysis['watch']:r.update(block=height,utc=stamp.isoformat())
for name,items in [('SN112-outside',analysis['watch']),('SN112-top-50',rows),('THOR-chain-buys',[r for r in rows if r['alias']])]:
    with (site/(name+'.csv')).open('w') as f:
        writer=csv.DictWriter(f,fieldnames=sorted({key for item in items for key in item}) if items else rows[0].keys())
        writer.writeheader()
        writer.writerows(items)
asof=datetime.fromisoformat(snapshot['as_of'].replace('Z','+00:00')).astimezone(timezone.utc)
info=asof.strftime('%d %b %Y %H:%M UTC')+(' (cached)' if fallback else '')
html=Path('index.template').read_text().replace('ANALYSIS_HERE',json.dumps(analysis,ensure_ascii=False)).replace('DATA_HERE',json.dumps(rows,ensure_ascii=False)).replace('PRICE_HERE',f'{price/1e9:.9f}').replace('SOURCE_HERE',info)
(site/'index.html').write_text(html)
(site/'block.json').write_text(str(height))
cache.write_text(json.dumps(snapshot,indent=2)+'\n')
print('Published data ready',height,stamp,len(rows),total)

"""Public trade evidence and finalized supply and swap statistics."""
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

FEED='https://therepublicus.github.io/sn112-token-analysis/trades.json'
CUTOFF=9457061
INTERNAL={'Team','Owner key','Owner mining wallet'}
OPTIONAL={'THOR Chain buys','Side fund'}
SUB='0x658faa385070e074c85bf6b568cf0555'
STORAGE={
 'out':SUB+'7837978cc6746112a2c9e680a18cfcb97000',
 'protocol':SUB+'ff7ebe49c2927c367a84c8fd80bbce7d7000',
 'burned':'0x22675d5b0c6bb35f892f28ed2a462afda5747a0c54d7c3c36fa930aea935e151b4bebf9c2fb937317000',
 'pool':SUB+'7a57dce016211512d1700561066b85a37000'
}
def supply(rpc,h):
    state=rpc('state_queryStorageAt',list(STORAGE.values()),h)[0]
    assert state['block']==h
    vals=dict(state['changes'])
    s={name:int.from_bytes(bytes.fromhex(vals[key][2:]),'little')/1e9 for name,key in STORAGE.items()}
    s['held']=s['out']-s['protocol']-s['burned']
    assert min(s.values())>0
    return s

def signals(feed,allowed):
    ts=feed['generated_at']
    datetime.fromisoformat(ts)
    by={}
    for t in feed['trades']+feed['exited']['trades']:
        k=t['coldkey']
        if k not in allowed or t['side'] not in ('buy','sell'):continue
        side=t['side']
        date=datetime.fromisoformat(t['ts']).astimezone(timezone.utc).isoformat()
        amount=round(float(t['tao']),2)
        by.setdefault(k,{})[(t['extrinsic'],side,t['block'],amount)]=(int(t['block']),date,side,amount)
    records={}
    for k,trades in by.items():
        events=sorted(trades.values())
        buys=[e for e in events if e[2]=='buy']
        sizes=Counter(b[3] for b in buys if b[3]>0)
        evidence=[]
        for size,n in sizes.most_common():
            days=len({b[1][:10] for b in buys if b[3]==size})
            if n>=5 and days>=3:
                evidence.append(f'{n} × {size:g} τ on {days} days')
                break
        rapid=[b for a,b in zip(events,events[1:]) if 0<b[0]-a[0]<=10]
        if len(rapid)>=4 and len({b[1][:10] for b in rapid})>=2:
            evidence.append(f'{len(rapid)} short gaps')
        records[k]=dict(first_buy=buys[0][1][:10] if buys else '',early=bool(buys and buys[0][0]<CUTOFF),
            pattern=' · '.join(evidence),buys=len(buys),sells=len(events)-len(buys),last_trade=events[-1][1][:10])
    return {'asof':ts,'records':records}

def analyze(rpc,fetch,h,rows,price):
    stats=supply(rpc,h)
    for r in rows:
        r['supply_pct']=100*r['alpha']/stats['held']
        r['outside']=r['category'] not in INTERNAL|OPTIONAL and not r['escrow']
    stats['internal']=sum(r['alpha'] for r in rows if r['category'] in INTERNAL)
    stats['optional']={cat:sum(r['alpha'] for r in rows if r['category']==cat) for cat in sorted(OPTIONAL)}
    stats['escrow']=sum(r['alpha'] for r in rows if r['escrow'])
    stats['residual']=stats['held']-sum(r['alpha'] for r in rows)
    assert stats['residual']>=0
    allowed={r['coldkey'] for r in rows if r['outside']}
    archive=Path('signals.json')
    cached=json.loads(archive.read_text()) if archive.exists() else None
    try:
        log=signals(fetch(FEED),allowed)
        assert log['records'] and (not cached or log['asof']>=cached['asof'])
        archive.write_text(json.dumps(log,indent=2)+'\n')
        stats['cached']=False
    except Exception as e:
        print('::warning::Using stored trade summaries',e)
        if not cached: raise
        log=cached
        stats['cached']=True
    stats['history']=datetime.fromisoformat(log['asof']).date().isoformat()
    prior=json.loads(Path('prior.json').read_text())
    for r in rows:
        r['pre_swap_alpha']=prior.get(r['coldkey'],'')
        ev=log['records'].get(r['coldkey'],{}) if r['outside'] else {}
        for key in ['early','first_buy','last_trade','buys','sells','pattern']:
            r[key]=ev.get(key,'')
    unlocked=sum(round(r['available_alpha']*1e9) for r in rows if r['outside'])
    stats['scenarios']=[]
    for pct in [10,25,50,100]:
        n=unlocked*pct//100
        raw=bytes.fromhex(rpc('state_call','SwapRuntimeApi_sim_swap_alpha_for_tao','0x7000'+n.to_bytes(8,'little').hex(),h)[2:])
        assert len(raw)==48
        amount,paid,_,fee,_,_= [int.from_bytes(raw[i:i+8],'little') for i in range(0,48,8)]
        assert 0<amount<=stats['pool']*1e9 and abs(paid+fee-n)<=2
        stats['scenarios'].append(dict(pct=pct,alpha=n/1e9,tao=amount/1e9,discount=100*(1-amount/(n*price/1e9))))
    return stats

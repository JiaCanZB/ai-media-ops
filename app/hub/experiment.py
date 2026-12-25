"""Offline experiment gate, immutable receipt, retrospective and rubric evaluation."""
from __future__ import annotations
import argparse, json, re, math, hashlib, statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path
from .feedback_ingest import envelope,raw_read,ref,save

METRICS=("views","likes","saves","comments","shares","follows")
AXES=("hook","title","narrative","originality","audience_benefit")
W=(25,20,20,20,15)
def check(ok):
    if not ok: raise ValueError("invalid experiment contract")
def date(v):
    check(type(v) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ",v))
    return datetime.fromisoformat(v.replace("Z","+00:00"))
def fields(obj,keys):
    check(type(obj) is dict and set(obj)==set(keys.split()))
def load(path,kind):
    raw=raw_read(path)
    check(path.name==kind+".md")
    return envelope(raw,kind),ref(path.name,raw)
def canon(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def digest(v):return hashlib.sha256(canon(v)).hexdigest()
def write(out,kind,source,data,summary):
    out.mkdir(parents=True,exist_ok=True)
    return save(out,kind,source,data,summary)
def scope(p):return p["data"]["scope"]
def same(a,b):return (a["project"],a["revision"])==(b["project"],b["revision"])
def seal(pred,output,published,simulated,ops_draft):
    p,pr=load(pred,"04-prediction");d=p["data"]
    check(simulated and d["mode"]=="synthetic" and d["blind_status"]=="fixture_only" and d["publish"] is False)
    check(date(published)>date(d["as_of"]))
    check(ref("quality-radar.svg",raw_read(pred.with_name("quality-radar.svg")))==d["radar"])
    od,odref=load(ops_draft,"creative-draft")
    check(same(od,p) and odref==d["ops_draft"] and od["data"]["topic_handoff"]==d["topic"] and od["data"]["publish"] is False)
    body={"prediction":pr,"scope":scope(p),"content":d["content"],"family":d["family"],
          "draft_sha256":d["draft_sha256"],"published":published,"simulated":True,"real_publish":False}
    return write(output,"06-publication-receipt",p,body,"合成回执；未产生实际外部发布。")
def retro(pred,receipt,actual,out):
    p,pr=load(pred,"04-prediction");r,rr=load(receipt,"06-publication-receipt")
    a,ar=load(actual,"07-actuals")
    pd,rd,ad=p["data"],r["data"],a["data"]
    check(same(p,r) and same(p,a) and rd["prediction"]==pr and ad["receipt"]==rr and ad["prediction"]==pr)
    check(pd["mode"]=="synthetic" and rd["simulated"] is True and ad["simulated"] is True and rd["real_publish"] is False)
    check(scope(p)==rd["scope"]==ad["scope"] and pd["content"]==rd["content"]==ad["content"])
    check(rd["draft_sha256"]==pd["draft_sha256"] and date(rd["published"])>date(pd["as_of"]))
    w=ad["window"]
    check(type(w) is int and w in (24,72,168) and date(ad["observed"])==date(rd["published"])+timedelta(hours=w))
    check(set(ad["metrics"])==set(METRICS))
    results={}
    for m,item in ad["metrics"].items():
        fields(item,"value missing_reason")
        v=item["value"]; f=pd["prediction"][str(w)][m]; center=f["p50"]
        check((v is None and item["missing_reason"] in ("unavailable","pending","not_supported")) or
              (type(v) is int and 0<=v<=10**12 and item["missing_reason"] is None))
        results[m]={"actual":v,"p50":center,"error":None if v is None or center is None else v-center,
            "in_interval":None if v is None or f["p10"] is None or f["p90"] is None else f["p10"]<=v<=f["p90"]}
    v=results["views"]["actual"];f=results["follows"]["actual"]
    growth=None if v is None or v==0 or f is None else 1000*f/v
    body={"prediction":pr,"receipt":rr,"actuals":ar,"scope":scope(p),"content":pd["content"],
          "family":pd["family"],"window":w,"scores":pd["scores"],"results":results,
          "follows_per_1000_views":growth,"simulated":True,"status":"awaiting_evidence" if growth is None else "reviewed"}
    return write(out,"08-retrospective",p,body,"区间与实际对账；单条证据不升级规则。")
def loss(rows,weights):
    # rank pairs, ties contribute half, exclude actual ties
    stats=[(sum(row["scores"][k]*w for k,w in zip(AXES,weights)),row["target"]) for row in rows]
    correct=total=0
    for i,(x,y) in enumerate(stats):
        for a,b in stats[:i]:
            if y==b:continue
            total+=1;correct+=1 if (x-a)*(y-b)>0 else .5 if x==a else 0
    return None if not total else correct/total
def fit_audit(payload,baseline=W):
    """One predeclared chronological split; local deterministic reference.
    A fixture audit cannot authorize real promotion."""
    fields(payload,"scope rows audit")
    rows=payload["rows"];check(type(rows) is list and len(rows)<=5000)
    families=set();content=set()
    for row in rows:
        fields(row,"scope family content published observed window scores target")
        check(row["scope"]==payload["scope"] and row["family"] not in families and row["content"] not in content
            and type(row["target"]) in (int,float) and math.isfinite(row["target"]) and row["target"]>=0)
        check(row["window"]==72 and date(row["observed"])==date(row["published"])+timedelta(hours=72))
        check(set(row["scores"])==set(AXES) and all(type(x) is int and 1<=x<=5 for x in row["scores"].values()))
        families.add(row["family"]);content.add(row["content"])
    rows=sorted(rows,key=lambda x:x["published"])
    if len(rows)<30:return {"status":"hold_small_sample","active":list(baseline)}
    train,test=rows[:-10],rows[-10:]
    if max(date(r["observed"]) for r in train)>=min(date(r["published"]) for r in test):
        return {"status":"hold_temporal_overlap","active":list(baseline)}
    candidates=[tuple(baseline)]
    for i in range(5):
        for j in range(5):
            if i!=j and baseline[j]>5:
                weights=list(baseline);weights[i]+=5;weights[j]-=5;candidates.append(tuple(weights))
    ranked=[(loss(train,w),w) for w in candidates]
    if any(s is None for s,w in ranked):return {"status":"hold_no_rank_evidence","active":list(baseline)}
    best=max(ranked,key=lambda z:(z[0],z[1]==tuple(baseline)))[1]
    base,new=loss(test,baseline),loss(test,best)
    report={"scope":payload["scope"],"train_n":len(train),"test_n":len(test),"base":base,"candidate":new,
            "baseline_weights":list(baseline),"weights":list(best),"dataset_digest":digest(rows)}
    # fixture audit must bind the exact immutable evaluation; no real promotion.
    audit=payload["audit"]
    local_pass=best!=tuple(baseline) and base is not None and new is not None and new>=base*1.05 and new>base
    accepted=local_pass and isinstance(audit,dict) and set(audit)=={"model","decision","evaluation_digest"} and (
        audit["model"]=="fixture-independent" and audit["decision"]=="pass" and audit["evaluation_digest"]==digest(report))
    return {"status":"fixture_pass" if accepted else "hold_old", "active":list(best if accepted else baseline),
            "report":report,"report_digest":digest(report),"real_promotion":False}
def trigger(reports, scope_value, metric="follows"):
    """Three consecutive mature signed deviations in the same scope."""
    check(metric in METRICS and type(reports) is list)
    seen=set(); ordered=[]
    for report in reports:
        fields(report,"scope content published window error")
        if report["scope"]!=scope_value or report["window"]!=72:continue
        check(report["content"] not in seen);seen.add(report["content"])
        published=date(report["published"]);value=report["error"]
        check(value is None or (type(value) in (int,float) and math.isfinite(value)))
        ordered.append((published,value))
    last=[v for _,v in sorted(ordered,key=lambda r:r[0])[-3:]]
    return len(last)==3 and all(v is not None for v in last) and (all(v>0 for v in last) or all(v<0 for v in last))

def transition(payload):
    """Fixture-only rule state transition with immutable history and rollback evidence."""
    fields(payload,"scope reports calibration state monitoring")
    state=payload["state"];fields(state,"current previous versions used_datasets")
    used=state["used_datasets"];check(type(used) is list and len(set(used))==len(used))
    versions=state["versions"];check(type(versions) is dict and state["current"] in versions)
    for key,weights in versions.items():
        check(type(weights) is list and len(weights)==5 and all(type(v) is int and v>=0 for v in weights) and sum(weights)==100)
        check(key==digest({"scope":payload["scope"],"weights":weights}))
    active=state["current"];old=state["previous"]
    check(old is None or old in versions)
    monitoring=payload["monitoring"]
    # Rollback only from strictly consecutive degraded observation windows with verified scope.
    fields(monitoring,"scope version windows")
    check(monitoring["scope"]==payload["scope"] and monitoring["version"]==active)
    windows=monitoring["windows"];check(type(windows) is list and len(windows)<=20)
    times=[]
    for window in windows:
        fields(window,"end baseline_mae active_mae")
        times.append(date(window["end"]))
        check(all(type(window[k]) in (int,float) and math.isfinite(window[k]) and window[k]>=0 for k in ("baseline_mae","active_mae")))
    check(times==sorted(set(times)))
    if old and len(windows)>=3 and all(w["active_mae"]>w["baseline_mae"]*1.10 for w in windows[-3:]):
        return {"status":"fixture_rollback","current":old,"previous":active,"versions":versions,"used_datasets":used,"real_promotion":False}
    if not trigger(payload["reports"],payload["scope"]):
        return {"status":"hold_no_trigger",**state,"real_promotion":False}
    calibration=payload["calibration"];check(calibration["scope"]==payload["scope"])
    result=fit_audit(calibration,versions[active])
    if result["status"]!="fixture_pass":
        return {"status":"hold_old",**state,"real_promotion":False}
    dataset=result["report"]["dataset_digest"]
    if dataset in used:return {"status":"hold_reused_validation",**state,"real_promotion":False}
    weights=result["active"];candidate=digest({"scope":payload["scope"],"weights":weights})
    if candidate==active:return {"status":"hold_same",**state,"real_promotion":False}
    return {"status":"fixture_promoted","current":candidate,"previous":active,
            "versions":{**versions,candidate:weights},"used_datasets":used+[dataset],"real_promotion":False}

def main():
    p=argparse.ArgumentParser(description=__doc__);subs=p.add_subparsers(dest="cmd",required=True)
    q=subs.add_parser("simulate-release");q.add_argument("--prediction",type=Path,required=True);q.add_argument("--out",type=Path,required=True);q.add_argument("--published",required=True);q.add_argument("--ops-draft",required=True,type=Path);q.add_argument("--simulate",action="store_true")
    q=subs.add_parser("retro")
    for k in ("prediction","receipt","actuals","out"):q.add_argument("--"+k,type=Path,required=True)
    q=subs.add_parser("calibrate");q.add_argument("--fixture",type=Path,required=True)
    q=subs.add_parser("transition");q.add_argument("--fixture",type=Path,required=True)
    a=p.parse_args()
    try:
        result=(seal(a.prediction,a.out,a.published,a.simulate,a.ops_draft) if a.cmd=="simulate-release" else
                retro(a.prediction,a.receipt,a.actuals,a.out) if a.cmd=="retro" else fit_audit(json.loads(raw_read(a.fixture))) if a.cmd=="calibrate" else transition(json.loads(raw_read(a.fixture))))
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    except (ValueError,KeyError,TypeError,OSError,OverflowError):p.exit(2,"experiment rejected\n")
if __name__=="__main__":main()

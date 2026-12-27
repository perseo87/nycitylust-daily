#!/usr/bin/env python3
"""Posts one approved photo a day to Instagram.   post.py [--dry-run]

Takes the first folder in queue/ that is not in state/posted.json. Posts only if:
the files are the approved ones (sha256), the access key belongs to the right account, and nothing went out today (New York date).
After the post comes its Story (story.jpg in the same folder), if there is one. A Story that fails never changes the post.
A post is written down before it is published, so a broken run cannot publish it twice.
Environment: IG_TOKEN (the access key, never printed), IMAGE_BASE (public address of this repository's files)."""
import datetime as dt,hashlib,json,os,re,subprocess,sys,time,urllib.error,urllib.parse,urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo
R=Path(__file__).resolve().parent; S=R/"state/posted.json"; ACCOUNT="nycitylust"
API=os.environ.get("IG_API","https://graph.facebook.com/v27.0")   # Meta's "Unified login"
WAIT=float(os.environ.get("IG_WAIT","60"))

def stop(m): print("STOP:",m); sys.exit(1)
def call(method,path,**q):
    data=urllib.parse.urlencode(dict(q,access_token=os.environ["IG_TOKEN"])); url=f"{API}/{path}"; body=None
    if method=="GET": url+="?"+data
    else: body=data.encode()
    r=urllib.request.Request(url,data=body,method=method)
    try:
        with urllib.request.urlopen(r,timeout=60) as x: return json.load(x)
    except urllib.error.HTTPError as e:
        try: m=json.load(e).get("error",{}); m=f"{m.get('message')} (code {m.get('code')}, {m.get('error_subcode')})"
        except Exception: m="no detail"
        stop(f"Instagram answered {e.code} on {method} {path.split('/')[-1]}: {m}")
    except OSError as e: stop(f"no connection on {method} {path.split('/')[-1]}: {type(e).__name__}")
def save(state,msg):
    S.parent.mkdir(exist_ok=True); S.write_text(json.dumps(state,indent=1)+"\n")
    for c in (["add","state/posted.json"],["commit","-m",msg],["push"]):
        if subprocess.run(["git",*c],cwd=R).returncode: stop("could not save the record with git "+c[0])
def size(b):
    if b[:2]!=b"\xff\xd8": return None
    i=2
    while i+9<len(b) and b[i]==255:
        if b[i+1] in (0xC0,0xC1,0xC2): return int.from_bytes(b[i+7:i+9],"big"),int.from_bytes(b[i+5:i+7],"big")
        i+=2+int.from_bytes(b[i+2:i+4],"big")
def check(d):
    p=json.loads((d/"post.json").read_text()); b=(d/"photo.jpg").read_bytes(); c=p["caption"]; wh=size(b)
    if hashlib.sha256(b+c.encode()+p["alt"].encode()).hexdigest()!=p["sha256"]: stop(d.name+": photo or text is not the approved one")
    if not wh or len(b)>8_000_000 or not .799<=wh[0]/wh[1]<=1.91: stop(d.name+": photo format")
    if len(c)>2200 or not 1<=len(re.findall(r"#\w+",c))<=5 or not 0<len(p["alt"])<=1000: stop(d.name+": text limits")
    return p
def ready(box):
    for _ in range(6):
        st=call("GET",box,fields="status_code")["status_code"]
        if st!="IN_PROGRESS": break
        time.sleep(WAIT)
    if st!="FINISHED": stop("Instagram did not accept the photo: "+st)
def story(state,user,today):
    k=next((k for k,v in state.items() if v["status"]=="posted" and v["date"]==today),None); f=R/"queue"/str(k)/"story.jpg"
    if not k or not f.exists(): print("No Story for today."); return
    s=state[k].get("story")
    if s and s["status"]=="posted": print("The Story is out already."); return
    if s:                                                # an earlier run stopped half way
        st=call("GET",s["container"],fields="status_code")["status_code"]
        if st=="PUBLISHED": s["status"]="posted"; save(state,"Story "+k+" (found after a stopped run)"); return
        if st not in ("EXPIRED","ERROR","FINISHED"): stop(k+": an earlier Story has status "+st+"; look at the account first")
    b=f.read_bytes()
    if hashlib.sha256(b).hexdigest()!=json.loads((f.parent/"post.json").read_text()).get("story_sha256") or size(b)!=(1080,1920) or len(b)>8_000_000: stop(k+": the Story is not the approved one")
    box=call("POST",f"{user}/media",media_type="STORIES",image_url=f"{os.environ.get('IMAGE_BASE','https://example.invalid')}/queue/{k}/story.jpg")["id"]; ready(box)
    state[k]["story"]=dict(status="publishing",container=box); save(state,"Publishing story "+k)
    state[k]["story"].update(status="posted",media=call("POST",f"{user}/media_publish",creation_id=box)["id"]); save(state,"Story "+k); print("Story posted.")
def main():
    dry="--dry-run" in sys.argv; state=json.loads(S.read_text()) if S.exists() else {}
    today=dt.datetime.now(ZoneInfo("America/New_York")).date().isoformat()
    queue=sorted(d for d in (R/"queue").iterdir() if d.is_dir()); done={k for k,v in state.items() if v["status"]=="posted"}
    open_=[k for k,v in state.items() if v["status"]!="posted"]; left=[d for d in queue if d.name not in done]
    if not dry and not os.environ.get("IG_TOKEN"): stop("the access key IG_TOKEN is missing")
    if not dry:
        user=[a["id"] for a in call("GET","me/assigned_instagram_accounts",fields="id,username").get("data",[]) if a.get("username")==ACCOUNT]
        if len(user)!=1: stop("the access key does not open the account "+ACCOUNT)
        user=user[0]
        for k in open_:                                  # an earlier run stopped half way
            st=call("GET",state[k]["container"],fields="status_code")["status_code"]
            if st=="PUBLISHED": state[k]["status"]="posted"; save(state,"Posted "+k+" (found after a stopped run)"); left=[d for d in left if d.name!=k]
            elif st in ("EXPIRED","ERROR","FINISHED"): del state[k]        # it did not go out
            else: stop(k+": an earlier try has status "+st+"; look at the account first")
    if any(v["status"]=="posted" and v["date"]==today for v in state.values()):
        print("Already posted today.")
        if not dry: story(state,user,today)
        return
    if not left: stop("the queue is empty")
    d=left[0]; p=check(d); url=f"{os.environ.get('IMAGE_BASE','https://example.invalid')}/queue/{d.name}/photo.jpg"
    print(f"Next: {d.name} ({len(left)} in the queue)\n{url}\n---\n{p['caption']}\n---")
    if len(left)<=7: print(f"::warning::Only {len(left)} posts are left in the queue.")
    if dry: print("DRY RUN: nothing was sent."); return
    box=call("POST",f"{user}/media",image_url=url,caption=p["caption"],alt_text=p["alt"])["id"]; ready(box)
    state[d.name]=dict(status="publishing",date=today,container=box); save(state,"Publishing "+d.name)
    state[d.name].update(status="posted",media=call("POST",f"{user}/media_publish",creation_id=box)["id"]); save(state,"Posted "+d.name); print("Posted."); story(state,user,today)
if __name__=="__main__": main()

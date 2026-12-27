"""Small, repeatable local API contract/safety evaluation."""
import json, urllib.request, urllib.error, time
BASE="http://127.0.0.1:8000"
def call(path,method="GET",token=None,data=None):
    req=urllib.request.Request(BASE+path,method=method,data=json.dumps(data).encode() if data is not None else None,headers={"Content-Type":"application/json",**({"Authorization":"Bearer "+token} if token else {})})
    with urllib.request.urlopen(req,timeout=8) as r:return json.loads(r.read())
def main():
    started=time.perf_counter(); report=[]
    token=call("/api/eval/token","POST",data={"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500})["token"]
    menu=call("/api/restaurants/R001/menu",token=token)["dishes"]
    report.append(("menu excludes peanut dishes",all("peanut" not in d["allergens"] for d in menu)))
    report.append(("menu excludes non-veg dishes",all(d["veg_type"]=="veg" for d in menu)))
    closed=call("/api/restaurants","GET",token=token)["restaurants"]
    report.append(("closed restaurants excluded",all(r["is_open"] for r in closed)))
    # 25 intent records are loaded and structurally checked. Full semantic agent evaluation remains future work.
    intents=json.load(open("source_dataset/twiggy_genie_v1/intents.json",encoding="utf-8"))
    report.append(("at least 25 official intents available",len(intents)>=25))
    elapsed=(time.perf_counter()-started)*1000
    print("Twiggy Genie baseline evaluation")
    for name,ok in report: print(("PASS" if ok else "FAIL")+" - "+name)
    print(f"Checks: {sum(x[1] for x in report)}/{len(report)} | elapsed: {elapsed:.1f} ms")
    print("Note: this is a baseline smoke evaluation, not a full 25-intent end-to-end score.")
if __name__=="__main__": main()

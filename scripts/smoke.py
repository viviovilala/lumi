import json, os, time, urllib.request, uuid
base=os.environ.get("STUDIO_URL","http://127.0.0.1:8080")
token=os.environ["STUDIO_API_TOKEN"]
def request(path,body=None,headers=None):
    h={"Authorization":"Bearer "+token,**(headers or {})}
    if body is not None: h["Content-Type"]="application/json"
    req=urllib.request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers=h)
    with urllib.request.urlopen(req,timeout=20) as response: return response.read()
job=json.loads(request("/api/v1/jobs",{"topic":"Hau smoke test","mode":"demo","scenes":2,"language":"en","voice":"none"},{"Idempotency-Key":str(uuid.uuid4())}))
path="/api/v1/jobs/"+job["id"]
for i in range(180):
    job=json.loads(request(path))
    if job["status"]=="succeeded":
        data=json.loads(request(path+"/artifact/qc"))
        assert data["width"]==720 and data["height"]==1280 and data["video_codec"]=="h264"
        print("PASS",job["id"],data);break
    if job["status"]=="failed": raise SystemExit(job)
    time.sleep(2)
else: raise SystemExit("Timed out")

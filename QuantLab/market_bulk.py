from pathlib import Path, PurePosixPath
import hashlib, json, tarfile, requests, shutil, time
base=Path(__file__).resolve().parent
root=base/"market"
root.mkdir(exist_ok=True)
archive=root/"qlib_bin.tar.gz"
dest=root/"historical_qlib"
url="https://github.com/chenditc/investment_data/releases/latest/download/qlib_bin.tar.gz"
if not archive.exists():
    temp=archive.with_suffix(".part")
    with requests.get(url,stream=True,timeout=(15,90)) as response:
        response.raise_for_status()
        total=int(response.headers.get("Content-Length","0"))
        if total and total>2_000_000_000:raise ValueError("Unexpected archive size")
        h=hashlib.sha256(); done=0; last=0
        with temp.open("wb") as f:
            for chunk in response.iter_content(1024*1024):
                if not chunk:continue
                done+=len(chunk)
                if done>2_000_000_000:raise ValueError("Archive exceeds size limit")
                h.update(chunk);f.write(chunk)
                if done-last>=50_000_000:
                    print("Downloaded MB:",round(done/1e6),"/",round(total/1e6),flush=True);last=done
            if total and done!=total:raise ValueError("Incomplete download")
        print("Archive SHA256:",h.hexdigest(),flush=True)
        temp.replace(archive)
else:
    print("Archive exists; reuse",archive.stat().st_size)
if (dest/"calendars"/"day.txt").exists():
    print("Historical data already extracted");exit()
dest.mkdir(exist_ok=True)
count=0; bytes_written=0
# Data-only extraction: never execute repository scripts, extract links, or allow path traversal.
with tarfile.open(archive,"r:gz") as tf:
    for member in tf:
        if not member.isfile():continue
        path=PurePosixPath(member.name)
        parts=path.parts
        if path.is_absolute() or ".." in parts:raise ValueError("Unsafe archive path")
        for i,p in enumerate(parts):
            if p in {"features","calendars","instruments"}:
                rel=parts[i:];break
        else:continue
        if not rel[-1].endswith((".bin",".txt")):continue
        target=dest.joinpath(*rel)
        if not target.resolve().is_relative_to(dest.resolve()):raise ValueError("Unsafe target")
        if member.size>100_000_000:raise ValueError("Unexpected member size")
        bytes_written+=member.size
        if bytes_written>12_000_000_000:raise ValueError("Unexpected expanded size")
        target.parent.mkdir(parents=True,exist_ok=True)
        with tf.extractfile(member) as src,target.open("wb") as dst:shutil.copyfileobj(src,dst)
        count+=1
        if count%10000==0:print("Extracted data files",count,flush=True)
dates=(dest/"calendars"/"day.txt").read_text().splitlines()
instruments=(dest/"instruments"/"all.txt").read_text().splitlines()
codes=sorted(set(s.split()[0] for s in instruments if s.strip()))
info={"source":url,"downloaded_at":time.strftime("%Y-%m-%dT%H:%M:%S"),"archive_bytes":archive.stat().st_size,"data_files":count,
"calendar_start":dates[0],"calendar_end":dates[-1],"calendar_days":len(dates),"instruments":len(codes),
"sh":sum(c.upper().startswith("SH") for c in codes),"sz":sum(c.upper().startswith("SZ") for c in codes),"bj":sum(c.upper().startswith("BJ") for c in codes),"other":sum(not c.upper().startswith(("SH","SZ","BJ")) for c in codes)}
(root/"historical_metadata.json").write_text(json.dumps(info,indent=2),encoding="utf-8")
print(json.dumps(info,indent=2))


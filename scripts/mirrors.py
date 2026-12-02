"""Push data/ to Hugging Face, Kaggle and Zenodo.

    python scripts/mirrors.py hf       # needs HF_TOKEN (optional HF_REPO, default <user>/instagram-top-accounts)
    python scripts/mirrors.py kaggle   # needs KAGGLE_USERNAME + KAGGLE_KEY
    python scripts/mirrors.py zenodo   # needs ZENODO_TOKEN; new version, state kept in zenodo.json

Each command exits 0 and prints "skip" when its credentials are missing.
"""
import datetime as dt
import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA = os.path.join(ROOT, "data")
SLUG = "instagram-top-accounts"
TITLE = "Most followed Instagram accounts: daily follower counts"
SOURCE = "https://fastsocial.co/most-followed-instagram-accounts"
# /instagram-stats now 301s here; method + columns live in this page's #data section
STATS = SOURCE
OPT_OUT = "https://fastsocial.co/data-request"
GITHUB = "https://github.com/FastSocialCo/instagram-top-accounts"


def manifest():
    with open(os.path.join(DATA, "manifest.json"), encoding="utf-8") as f:
        return json.load(f)


def description(m):
    return (
        "Daily public follower counts for the most-followed Instagram accounts, from FastSocial Top Charts. "
        "%d readings of %d accounts, %s to %s. The top 500 accounts are read every day, the rest every five days. "
        "Private accounts are left out. Licence: CC BY 4.0, credit FastSocial and link to %s. "
        "Columns and method: %s#data. Updated daily: %s"
        % (m["rows"], m["accounts"], m["start"], m["end"], SOURCE, STATS, GITHUB)
    )


# ---------------------------------------------------------------- Hugging Face
def hf():
    token = os.environ.get("HF_TOKEN")
    if not token:
        print("hf: skip (no HF_TOKEN)")
        return
    from huggingface_hub import HfApi

    api = HfApi(token=token)
    repo = os.environ.get("HF_REPO") or "%s/%s" % (api.whoami()["name"], SLUG)
    api.create_repo(repo, repo_type="dataset", exist_ok=True, private=False)
    m = manifest()
    n = m["rows"]
    size = "n<1K" if n < 1000 else "1K<n<10K" if n < 10000 else "10K<n<100K" if n < 100000 else "100K<n<1M"
    card = (
        "---\n"
        "license: cc-by-4.0\n"
        "pretty_name: \"%s\"\n"
        "language:\n- en\n"
        "source_datasets:\n- original\n"
        "task_categories:\n- time-series-forecasting\n- tabular-regression\n"
        "tags:\n- instagram\n- social-media\n- followers\n- time-series\n"
        "size_categories:\n- %s\n"
        "configs:\n- config_name: daily\n  data_files: daily.csv\n  default: true\n"
        "- config_name: latest\n  data_files: latest.csv\n"
        "---\n\n" % (TITLE, size)
    )
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        body = f.read()
    tmp = tempfile.mkdtemp()
    try:
        for name in ("daily.csv", "latest.csv", "manifest.json"):
            shutil.copy(os.path.join(DATA, name), tmp)
        shutil.copytree(os.path.join(DATA, "monthly"), os.path.join(tmp, "monthly"))
        with open(os.path.join(tmp, "README.md"), "w", encoding="utf-8") as f:
            f.write(card + body.replace("data/", ""))
        api.upload_folder(folder_path=tmp, repo_id=repo, repo_type="dataset",
                          commit_message="Daily update %s" % m["end"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("hf: https://huggingface.co/datasets/%s" % repo)


# ---------------------------------------------------------------- Kaggle
COLUMNS = [
    ("date", "Day of the reading (UTC), YYYY-MM-DD", "datetime"),
    ("username", "Instagram username, without the @", "string"),
    ("followers", "Public follower count shown on the profile that day", "integer"),
    ("name", "Display name", "string"),
    ("category", "Main category: Sports, Music, Film & TV, Creators, Fashion & beauty, Brands, Media, Public figures, or blank", "string"),
    ("country", "Two-letter country code (ISO 3166-1), blank when unknown", "string"),
    ("type", "person or org", "string"),
    ("rank", "Rank by followers at the latest reading, among the accounts tracked (same as Top Charts)", "integer"),
    ("also_in", "Other categories the account belongs to, separated by '; '. Blank for most accounts", "string"),
    ("countries", "Every country the account is tied to, main country first, separated by ';' (for example US;GA). For people these are their citizenships, so most rows have one code", "string"),
]


def kaggle_env():
    user = os.environ.get("KAGGLE_USERNAME")
    key = os.environ.get("KAGGLE_KEY")
    if not user or not key:
        return None
    if key.startswith("KGAT_"):
        # new-style API tokens are read from KAGGLE_API_TOKEN by kaggle>=1.8
        os.environ["KAGGLE_API_TOKEN"] = key
    return user


def kaggle_meta(ref, m):
    schema = {"fields": [{"name": n, "description": d, "type": t} for n, d, t in COLUMNS]}
    desc = (
        "Daily public follower counts for the most-followed Instagram accounts, from "
        "[FastSocial Top Charts](%s).\n\n"
        "## Provenance\n"
        "- **Source:** the public follower count shown on each account's Instagram profile, read by FastSocial.\n"
        "- **Collection:** the top 500 accounts are read every day, the rest every five days, at about 05:10 UTC. "
        "Readings start 25 Sep 2026. Counts are not estimated or adjusted.\n"
        "- **Accounts:** candidates come from Wikidata entries that list an Instagram username, plus a short hand-kept list. "
        "Private accounts are left out, and accounts can opt out at %s; removed accounts leave the whole history.\n"
        "- **Method and column notes:** %s#data\n\n"
        "## Update frequency\n"
        "Daily. A new version is published every morning (UTC) by an automated job from "
        "[GitHub](%s).\n\n"
        "## Files\n"
        "- `daily.csv`: every reading, one row per account per day it was read (%d rows, %d accounts, %s to %s).\n"
        "- `latest.csv`: the newest reading per account, ordered by rank.\n\n"
        "## Licence\n"
        "CC BY 4.0. Credit \"FastSocial\" and link to %s.\n"
        % (SOURCE, OPT_OUT, STATS, GITHUB, m["rows"], m["accounts"], m["start"], m["end"], SOURCE)
    )
    return {
        "title": "Most Followed Instagram Accounts Daily",
        "id": ref,
        "subtitle": "Daily public follower counts of the 2,000 biggest Instagram accounts",
        "description": desc,
        "keywords": ["social networks", "internet", "popular culture", "tabular", "data visualization"],
        "licenses": [{"name": "CC-BY-4.0"}],
        "resources": [
            {"path": "daily.csv",
             "description": "Every reading since %s: one row per account per day it was read. The top 500 accounts "
                            "have a row every day, the rest every five days." % m["start"],
             "schema": schema},
            {"path": "latest.csv",
             "description": "The newest reading for each account, ordered by rank. Same columns as daily.csv.",
             "schema": schema},
        ],
    }


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    out = (r.stdout + r.stderr).strip()
    print("kaggle:", out[-1500:])
    if r.returncode != 0 or "error" in out.lower():
        sys.exit(1)


def update_kaggle_metadata(ref, m):
    """Re-apply subtitle, description, tags and file/column notes after each version.

    Downloads the settings file, edits it and sends it back, in-process so the update's reply can be
    checked. The file has been plain JSON with the settings under "info" (kaggle 2.x), a JSON string
    inside JSON (older CLI) and a flat dict; all three are handled. Kaggle has started answering the
    update with an empty 2xx body, which the client fails to parse; the HTTP status already passed,
    so that is treated as success.
    """
    from kaggle import api

    want = kaggle_meta(ref, m)
    files = {r["path"]: r for r in want["resources"]}
    cols = {n: (d, t) for n, d, t in COLUMNS}
    tmp = tempfile.mkdtemp()
    try:
        path = api.dataset_metadata(ref, tmp)
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        doc = json.loads(raw) if isinstance(raw, str) else raw
        md = doc["info"] if isinstance(doc.get("info"), dict) else doc
        md["subtitle"] = want["subtitle"]
        md["description"] = want["description"]
        md["keywords"] = want["keywords"]
        if not md.get("data"):
            md["data"] = [{"name": n, "description": "", "columns": []} for n in files]
        for fobj in md["data"]:
            name = fobj.get("name") or fobj.get("path")
            if name not in files:
                continue
            fobj["description"] = files[name]["description"]
            have = fobj.get("columns") or []
            if have:
                for c in have:
                    if c.get("name") in cols:
                        c["description"] = cols[c["name"]][0]
            else:
                fobj["columns"] = [{"name": n, "description": d, "type": t} for n, (d, t) in cols.items()]
        print("kaggle: metadata files=%s" % [f.get("name") for f in md.get("data") or []])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        try:
            api.dataset_metadata_update(ref, tmp)
        except json.JSONDecodeError:
            print("kaggle: metadata update returned an empty body (HTTP ok), treated as success")
            return
        print("kaggle: metadata updated")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def kaggle():
    user = kaggle_env()
    if not user:
        print("kaggle: skip (no KAGGLE_USERNAME/KAGGLE_KEY)")
        return
    m = manifest()
    ref = "%s/%s" % (user, SLUG)
    tmp = tempfile.mkdtemp()
    try:
        for name in ("daily.csv", "latest.csv"):
            shutil.copy(os.path.join(DATA, name), tmp)
        with open(os.path.join(tmp, "dataset-metadata.json"), "w", encoding="utf-8") as f:
            json.dump(kaggle_meta(ref, m), f, indent=1)
        exists = subprocess.run(["kaggle", "datasets", "status", ref], capture_output=True, text=True)
        if exists.returncode == 0 and "ready" in (exists.stdout + exists.stderr).lower():
            run(["kaggle", "datasets", "version", "-p", tmp, "-m", "Daily update %s" % m["end"]])
        else:
            run(["kaggle", "datasets", "create", "-p", tmp, "--public"])
        try:
            update_kaggle_metadata(ref, m)
        except (Exception, SystemExit) as e:
            # the new version is already published; a failed settings refresh must not fail the job
            print("::warning::kaggle: metadata update failed (%s: %s); dataset version is published"
                  % (type(e).__name__, str(e)[:200]))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("kaggle: https://www.kaggle.com/datasets/%s" % ref)


def kaggle_meta_only():
    user = kaggle_env()
    if not user:
        print("kaggle_meta: skip (no KAGGLE_USERNAME/KAGGLE_KEY)")
        return
    update_kaggle_metadata("%s/%s" % (user, SLUG), manifest())


def kaggle_kernel():
    user = kaggle_env()
    if not user:
        print("kaggle_kernel: skip (no KAGGLE_USERNAME/KAGGLE_KEY)")
        return
    src = os.path.join(ROOT, "kaggle", "notebook")
    tmp = tempfile.mkdtemp()
    try:
        shutil.copy(os.path.join(src, "quick-look.ipynb"), tmp)
        meta = {
            "id": "%s/instagram-top-accounts-quick-look" % user,
            "title": "Instagram top accounts: quick look",
            "code_file": "quick-look.ipynb",
            "language": "python",
            "kernel_type": "notebook",
            "is_private": False,
            "enable_gpu": False,
            "enable_internet": False,
            "dataset_sources": ["%s/%s" % (user, SLUG)],
            "competition_sources": [],
            "kernel_sources": [],
        }
        with open(os.path.join(tmp, "kernel-metadata.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=1)
        run(["kaggle", "kernels", "push", "-p", tmp])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- Zenodo
ZAPI = "https://zenodo.org/api"
ZSTATE = os.path.join(ROOT, "zenodo.json")


def zreq(method, url, token, body=None, raw=None, ctype="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Bearer " + token)
    if data is not None:
        req.add_header("Content-Type", ctype)
    with urllib.request.urlopen(req, timeout=120) as r:
        txt = r.read()
    return json.loads(txt) if txt else {}


def zenodo():
    token = os.environ.get("ZENODO_TOKEN")
    if not token:
        print("zenodo: skip (no ZENODO_TOKEN)")
        return
    m = manifest()
    state = {}
    if os.path.exists(ZSTATE):
        with open(ZSTATE, encoding="utf-8") as f:
            state = json.load(f)
    if state.get("last_end") == m["end"]:
        print("zenodo: skip (already published %s)" % m["end"])
        return
    if state.get("latest_id"):
        nv = zreq("POST", "%s/deposit/depositions/%s/actions/newversion" % (ZAPI, state["latest_id"]), token)
        draft = zreq("GET", nv["links"]["latest_draft"], token)
        for f in draft.get("files", []):
            zreq("DELETE", f["links"]["self"], token)
    else:
        draft = zreq("POST", ZAPI + "/deposit/depositions", token, body={})
    bucket = draft["links"]["bucket"]
    gz = gzip.compress(open(os.path.join(DATA, "daily.csv"), "rb").read())
    zreq("PUT", bucket + "/instagram-top-accounts-daily.csv.gz", token, raw=gz, ctype="application/octet-stream")
    zreq("PUT", bucket + "/latest.csv", token, raw=open(os.path.join(DATA, "latest.csv"), "rb").read(),
         ctype="application/octet-stream")
    meta = {"metadata": {
        "upload_type": "dataset",
        "title": TITLE,
        "creators": [{"name": "FastSocial"}],
        "description": description(m),
        "license": "cc-by-4.0",
        "access_right": "open",
        "version": m["end"],
        "publication_date": dt.date.today().isoformat(),
        "keywords": ["Instagram", "social media", "followers", "time series", "open data"],
        "related_identifiers": [
            {"identifier": SOURCE, "relation": "isDerivedFrom", "resource_type": "dataset", "scheme": "url"},
            {"identifier": STATS + "#data", "relation": "isDocumentedBy", "scheme": "url"},
            {"identifier": GITHUB, "relation": "isSupplementTo", "scheme": "url"},
        ],
    }}
    zreq("PUT", draft["links"]["self"], token, body=meta)
    pub = zreq("POST", draft["links"]["publish"], token)
    state.update({"latest_id": pub["id"], "concept_doi": pub.get("conceptdoi"),
                  "latest_doi": pub.get("doi"), "last_end": m["end"]})
    with open(ZSTATE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
        f.write("\n")
    print("zenodo: published %s (concept %s)" % (pub.get("doi"), pub.get("conceptdoi")))


if __name__ == "__main__":
    {"hf": hf, "kaggle": kaggle, "kaggle_kernel": kaggle_kernel, "kaggle_meta": kaggle_meta_only, "zenodo": zenodo}[sys.argv[1]]()

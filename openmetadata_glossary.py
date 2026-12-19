"""Read and write the business glossary in a local OpenMetadata (http://localhost:8585).

python openmetadata_glossary.py seed   -> creates glossary "golden_mayor" from glossary.md
agent.py with GLOSSARY=openmetadata    -> calls glossary_text() to build the prompt section

Auth: OM_TOKEN (a bot JWT from Settings > Bots), else the local default admin login.
"""
import base64
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("OM_URL", "http://localhost:8585")
GLOSSARY_NAME = "golden_mayor"
HERE = os.path.dirname(__file__)


def _request(method, path, token=None, body=None):
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read() or "{}")


def token():
    if os.environ.get("OM_TOKEN"):
        return os.environ["OM_TOKEN"]
    # shortcut: local quickstart default admin; real deployments use a bot token (OM_TOKEN)
    pw = base64.b64encode(b"admin").decode()
    return _request("POST", "/api/v1/users/login", body={"email": "admin@open-metadata.org", "password": pw})["accessToken"]


def parse_glossary_md(folder=HERE):
    """glossary.md lines look like: - **Term**: definition"""
    terms = []
    for line in open(os.path.join(folder, "glossary.md")):
        m = re.match(r"- \*\*(.+?)\*\*(?: \((.+?)\))?: (.+)", line.strip())
        if m:
            name, qualifier, desc = m.groups()
            terms.append({"displayName": name + (f" ({qualifier})" if qualifier else ""),
                          "name": re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_"), "description": desc})
    return terms


def seed():
    t = token()
    try:
        _request("POST", "/api/v1/glossaries", t, {
            "name": GLOSSARY_NAME, "displayName": "Golden Mayor business glossary",
            "description": "Business definitions the SQL agent must follow."})
    except urllib.error.HTTPError as e:
        if e.code != 409:  # 409 = already exists, fine on re-seed
            raise
    for term in parse_glossary_md():
        body = {**term, "glossary": GLOSSARY_NAME}
        try:
            _request("POST", "/api/v1/glossaryTerms", t, body)
        except urllib.error.HTTPError as e:
            # OpenMetadata 2.0.5 answers a duplicate term with 400 "already exists", not 409
            if e.code != 409 and "already exists" not in e.read().decode():
                raise
            _request("PUT", "/api/v1/glossaryTerms", t, body)  # update description on re-seed
        print("seeded", term["displayName"])


def glossary_text():
    data = _request("GET", f"/api/v1/glossaryTerms?directChildrenOf={GLOSSARY_NAME}&limit=1000", token())["data"]
    # shortcut: OM returns terms alphabetically; keep glossary.md order (order may change scores), unknown terms last
    order = [t["name"] for t in parse_glossary_md()]
    data.sort(key=lambda d: order.index(d["name"]) if d["name"] in order else len(order))
    # OpenMetadata stores descriptions HTML-escaped (&#96; for a backtick); unescape for the prompt
    return prompt_text([{"displayName": d.get("displayName") or d["name"], "description": html.unescape(d.get("description", ""))} for d in data])


def prompt_text(terms):
    """The glossary section of the prompt. The heading stays the same when the terms come from glossary.md
    (GLOSSARY=files), so both routes send the model the exact text the eval measured."""
    lines = [f"- **{t['displayName']}**: {t['description']}" for t in terms]
    return ("# Business glossary (from OpenMetadata)\n\n"
            "Definitions the company uses. Apply them whenever a question uses these terms.\n\n" + "\n".join(lines))


if __name__ == "__main__":
    if sys.argv[1:] == ["seed"]:
        seed()
    print(glossary_text())

"""Try Citation Gate without Portable Computer: starts server.py and plays the model's part on the sample.
The titles are typed in this script. It uses the network for the lookups."""
import json
import subprocess
import sys
from pathlib import Path

TITLES = ["The PRISMA 2020 statement: an updated guideline for reporting systematic reviews",
          "Highly accurate protein structure prediction with AlphaFold",
          "Daily breathing exercises cure chronic knee pain in adults",
          "The PRISMA 2020 statement"]
IDS = ["10.1136/bmj.n71", "10.1038/s41586-021-03819-2", "10.1056/NEJMoa2034577", "PMID:33782057"]
call = {"name": "check_document", "arguments": {"name": "sample-leaflet.md", "citations": [
    {"identifier": i, "claimed_title": t} for i, t in zip(IDS, TITLES)]}}
messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": call}]
server = Path(__file__).resolve().parent.parent / "server.py"
done = subprocess.run([sys.executable, str(server)], input="".join(json.dumps(m) + "\n" for m in messages),
                      capture_output=True, text=True, timeout=120)
reply = json.loads(done.stdout.splitlines()[-1])["result"]
if reply["isError"]:
    sys.exit(reply["content"][0]["text"])
out = json.loads(reply["content"][0]["text"])
for row in out["results"]:
    print(row["verdict"], row["identifier"])
print("Report:", out["report_saved_to"])

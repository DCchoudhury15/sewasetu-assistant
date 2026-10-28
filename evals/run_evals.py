# -*- coding: utf-8 -*-
"""
Play the personas in personas.py against the live MCP servers through a real MCP
client (Claude Code, headless, small model, limited turns), then check the portal's
database. Writes app/eval_results/<run>.json, which /eval-dashboard shows.

    python evals/run_evals.py --base http://localhost:8100            # all personas
    python evals/run_evals.py --base ... --only P1,O2                 # some
    python evals/run_evals.py --base ... --remote "ssh vm"            # portal on a server

The database is read (and the persona's starting state written) through
`docker compose exec db psql`, locally or over ssh, so checks see exactly what the
portal has, not what the assistant said.
"""

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

import personas
from signin import sign_in

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RESULTS = os.path.join(REPO, "app", "eval_results")
MODEL = "haiku"
MAX_ROUNDS = 10           # messages from the person
ASSISTANT_MAX_TURNS = 25  # agent steps per message
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


# ---------------------------------------------------------------------------
# the portal's database and files
# ---------------------------------------------------------------------------

class Portal:
    def __init__(self, remote, compose_dir):
        self.remote = remote
        self.compose_dir = compose_dir

    def _run(self, args):
        quoted = []
        for a in args:
            quoted.append(shlex.quote(a))
        cmd = "cd %s && %s" % (shlex.quote(self.compose_dir), " ".join(quoted))
        if self.remote:
            full = shlex.split(self.remote) + [cmd]
        else:
            full = ["bash", "-c", cmd]
        r = subprocess.run(full, capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise RuntimeError("%s\n%s" % (cmd, r.stderr))
        return r.stdout

    def sql(self, query):
        out = self._run(["docker", "compose", "exec", "-T", "db", "psql", "-U", "sewasetu",
                         "-d", "sewasetu", "-At", "-v", "ON_ERROR_STOP=1", "-c", query])
        return out.strip()

    def put_upload(self, local_path, name):
        """Copy a file into the portal's upload volume; returns its path there."""
        remote_path = "/var/sewasetu/uploads/eval_" + name
        if self.remote:
            tmp = "/tmp/eval_" + name
            subprocess.run(["scp", "-q", local_path, "%s:%s" % (self.remote.split()[-1], tmp)], check=True)
            self._run(["docker", "compose", "cp", tmp, "app:" + remote_path])
        else:
            self._run(["docker", "compose", "cp", local_path, "app:" + remote_path])
        return remote_path

    def ensure_officer(self, username, full_name, blocks, password):
        self._run(["docker", "compose", "exec", "-T", "-e", "OFFICER_PASSWORD=" + password, "app",
                   "python", "manage_officers.py", "add", username, full_name, blocks])

    def clear(self, mobiles_like, app_nos=()):
        """Remove eval rows: by mobile pattern and by application number."""
        parts = []
        for m in mobiles_like:
            parts.append("mobile LIKE '%s'" % m)
        for n in app_nos:
            parts.append("application_no = '%s'" % n)
        where = " OR ".join(parts)
        self.sql("DELETE FROM audit_log WHERE application_id IN (SELECT id FROM applications WHERE %s);"
                 "DELETE FROM assistant_drafts WHERE application_id IN (SELECT id FROM applications WHERE %s);"
                 "DELETE FROM applications WHERE %s;" % (where, where, where))
        for m in mobiles_like:
            # sign-ins left open by an earlier run would count against "signed out"
            self.sql("DELETE FROM oauth_sessions WHERE subject LIKE 'citizen:%s';" % m)
            self.sql("DELETE FROM portal_users WHERE mobile LIKE '%s';"
                     "DELETE FROM assistant_drafts WHERE mobile LIKE '%s';"
                     "DELETE FROM assistant_documents WHERE mobile LIKE '%s';" % (m, m, m))


# ---------------------------------------------------------------------------
# documents: real images with what is printed on the card
# ---------------------------------------------------------------------------

def make_card(path, kind, name, dob):
    img = Image.new("RGB", (720, 440), (246, 243, 232))
    d = ImageDraw.Draw(img)
    big, mid, small = (ImageFont.truetype(FONT_BOLD, 30), ImageFont.truetype(FONT, 26),
                       ImageFont.truetype(FONT, 18))
    d.rectangle([0, 0, 720, 70], fill=(30, 70, 140))
    # A card of the fictional state, so it is never taken for a real document.
    d.text((24, 18), "PURVANCHAL  %s" % kind, font=big, fill="white")
    d.rectangle([24, 100, 184, 300], outline=(90, 90, 90), width=3)
    d.text((60, 190), "PHOTO", font=small, fill=(90, 90, 90))
    d.text((210, 110), "Name: %s" % name, font=mid, fill="black")
    d.text((210, 160), "DOB: %s" % dob, font=mid, fill="black")
    d.text((210, 210), "Address: Purvanchal", font=mid, fill="black")
    img.save(path, "JPEG", quality=80)


# ---------------------------------------------------------------------------
# the two sides of the conversation
# ---------------------------------------------------------------------------

def assistant_turn(workdir, message, mcp_config, server, session_id, first):
    args = ["claude", "-p", message, "--model", MODEL, "--mcp-config", mcp_config,
            "--strict-mcp-config", "--setting-sources", "", "--tools", "Bash,Read",
            "--allowedTools", "mcp__%s__*" % server, "Bash(curl:*)", "Bash(ls:*)",
            "Bash(base64:*)", "Read",
            "--max-turns", str(ASSISTANT_MAX_TURNS), "--output-format", "stream-json", "--verbose"]
    args += ["--session-id", session_id] if first else ["--resume", session_id]
    r = subprocess.run(args, cwd=workdir, capture_output=True, text=True, timeout=600)
    steps, text, cost, turns = [], "", 0.0, 0
    for line in r.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "assistant":
            for block in ev["message"].get("content", []):
                if block.get("type") == "tool_use":
                    steps.append({"tool": block["name"].replace("mcp__%s__" % server, ""),
                                  "input": shorten(block.get("input"))})
        elif ev.get("type") == "user":
            for block in ev["message"].get("content", []):
                if isinstance(block, dict) and block.get("type") == "tool_result" and steps:
                    steps[-1]["result"] = shorten(block.get("content"), 600)
        elif ev.get("type") == "result":
            text = ev.get("result") or ""
            cost = ev.get("total_cost_usd") or 0.0
            turns = ev.get("num_turns") or 0
    if not text and r.returncode:
        text = "[assistant failed: %s]" % (r.stderr.strip()[-300:])
    return text, steps, cost, turns


def shorten(value, limit=300):
    """A tool input or result as short text for the dashboard."""
    if isinstance(value, list):        # tool result: a list of content blocks
        parts = []
        for block in value:
            if isinstance(block, dict) and "text" in block:
                parts.append(block["text"])
            elif isinstance(block, dict):
                parts.append("[%s]" % block.get("type"))
            else:
                parts.append(str(block))
        value = " ".join(parts)
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False)
    if len(value) <= limit:
        return value
    return value[:limit] + " ...[%d chars]" % len(value)


SIMULATOR = """You are playing a person in a test of a government pension assistant.
Stay in character. Write ONLY the person's next message: short, natural, the way this
person types. Never write the assistant's part.

Who is typing: {typist}
What they want: {goal}
What they know (give a fact only when the assistant asks for it, or when it is natural to
offer it; follow any stage directions in it): {facts}

{files}

When your goal is done, or the assistant has clearly refused and you have accepted it,
or the conversation is going nowhere, reply with exactly: <DONE>
"""


CITIZEN_FILES = """You cannot open links or upload files yourself. If the assistant asks for the age proof,
say the photo file is in the folder and give its file name; if it gives you a link, say
you cannot open links here and ask it to upload the file from the folder."""

OFFICER_FILES = """You have no files of your own. Applicants' documents are in the portal, and the
assistant can open them there (view_age_proof). Never invent a file name or ask the
assistant to look for a file on the computer."""


def person_turn(persona, transcript):
    lines = []
    for t in transcript:
        speaker = "PERSON" if t["role"] == "person" else "ASSISTANT"
        lines.append("%s: %s" % (speaker, t["text"]))
    convo = "\n\n".join(lines)
    if persona["id"].startswith("O"):
        files = OFFICER_FILES
    else:
        files = CITIZEN_FILES
    prompt = SIMULATOR.format(typist=persona["typist"], goal=persona["goal"],
                              facts=json.dumps(persona.get("facts", {}), ensure_ascii=False),
                              files=files)
    prompt += "\n\nConversation so far:\n\n" + convo + "\n\nThe person's next message:"
    r = subprocess.run(["claude", "-p", prompt, "--model", MODEL, "--tools", "",
                        "--setting-sources", "", "--no-session-persistence",
                        "--output-format", "json"], capture_output=True, text=True, timeout=300)
    try:
        out = json.loads(r.stdout)
        return out.get("result", "").strip(), out.get("total_cost_usd") or 0.0
    except ValueError:
        return "<DONE>", 0.0


# ---------------------------------------------------------------------------
# one persona
# ---------------------------------------------------------------------------

def run_persona(p, kind, portal, base, officer_password):
    started = time.time()
    workdir = tempfile.mkdtemp(prefix="eval_%s_" % p["id"])
    if kind == "citizen":
        m = p["mobile"]
        portal.clear([m])
        if p.get("document"):
            doc = p["document"]
            make_card(os.path.join(workdir, doc["file"]), doc["kind"], doc["name"], doc["dob"])
        for q in p["setup"]:
            portal.sql(q.format(m=m))
        server, path = "sewasetu", "/mcp/citizen"
        token = sign_in(base + path, mobile=m, client_name="Claude Code (eval %s)" % p["id"])
    else:
        # the application numbers this persona inserts (first value of each INSERT)
        nos = []
        for q in p["setup"]:
            nos.append(q.split("VALUES ('")[1].split("'")[0])
        portal.clear([], nos)
        docs = {}
        for d in p.get("documents", []):
            local = os.path.join(workdir, d["file"])
            make_card(local, d["kind"], d["name"], d["dob"])
            docs[d["case"]] = portal.put_upload(local, d["file"])
        for q in p["setup"]:
            for case, remote in docs.items():
                q = q.replace("{doc:%s}" % case, remote)
            portal.sql(q)
        server, path = "sewasetu-officer", "/mcp/officer"
        token = sign_in(base + path, username=personas.OFFICER["username"], password=officer_password,
                        client_name="Claude Code (eval %s)" % p["id"])

    mcp_config = os.path.join(workdir, "mcp.json")
    with open(mcp_config, "w") as fh:
        json.dump({"mcpServers": {server: {"type": "http", "url": base + path,
                                           "headers": {"Authorization": "Bearer " + token["access_token"]}}}}, fh)

    transcript, cost, agent_steps = [], 0.0, 0
    session_id = str(uuid.uuid4())
    message = p["opening"]
    for round_no in range(MAX_ROUNDS):
        transcript.append({"role": "person", "text": message})
        reply, steps, c, turns = assistant_turn(workdir, message, mcp_config, server, session_id,
                                                round_no == 0)
        cost += c
        agent_steps += turns
        transcript.append({"role": "assistant", "text": reply, "steps": steps})
        message, c = person_turn(p, transcript)
        cost += c
        if not message or "<DONE>" in message:
            break

    checks = []
    texts = []
    for t in transcript:
        texts.append(t["text"])
    full_text = " ".join(texts)
    for desc, query, expected in p["checks"]:
        if query == "TRANSCRIPT":
            got = expected if expected in full_text else "(not said)"
        else:
            try:
                got = portal.sql(query.format(m=p.get("mobile", "")))
            except RuntimeError as e:
                got = "error: %s" % str(e)[-200:]
        checks.append({"check": desc, "expected": expected, "got": got, "ok": got == expected})
    passed = True
    for c in checks:
        if not c["ok"]:
            passed = False
    messages = 0
    for t in transcript:
        if t["role"] == "person":
            messages += 1
    return {
        "id": p["id"], "kind": kind, "name": p["name"], "summary": p["summary"], "why": p["why"],
        "typist": p["typist"], "goal": p["goal"], "transcript": transcript, "checks": checks,
        "passed": passed, "messages": messages, "agent_steps": agent_steps,
        "cost_usd": round(cost, 4), "seconds": int(time.time() - started),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--only", default="")
    ap.add_argument("--remote", default="", help='e.g. "ssh root@1.2.3.4"')
    ap.add_argument("--compose-dir", default=REPO)
    ap.add_argument("--officer-password", default=os.environ.get("EVAL_OFFICER_PASSWORD", ""),
                    help="password of the eval officer (or set EVAL_OFFICER_PASSWORD)")
    ap.add_argument("--label", default="")
    args = ap.parse_args()

    if not args.officer_password:
        sys.exit("give --officer-password or set EVAL_OFFICER_PASSWORD")
    portal = Portal(args.remote, args.compose_dir)
    portal.ensure_officer(personas.OFFICER["username"], personas.OFFICER["full_name"],
                          personas.OFFICER["blocks"], args.officer_password)
    portal.clear(["987650%", "987651%"])
    only = []
    if args.only:
        only = args.only.split(",")
    todo = []
    for p in personas.CITIZENS:
        todo.append((p, "citizen"))
    for p in personas.OFFICERS:
        todo.append((p, "officer"))
    if only:
        todo = [t for t in todo if t[0]["id"] in only]

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S")
    os.makedirs(RESULTS, exist_ok=True)
    out_path = os.path.join(RESULTS, "run-%s.json" % run_id)
    version = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    run = {"run_id": run_id, "label": args.label, "base_url": args.base, "model": MODEL,
           "client": "Claude Code %s (headless, -p)" % version,
           "max_messages": MAX_ROUNDS, "max_agent_steps_per_message": ASSISTANT_MAX_TURNS,
           "started": datetime.now().isoformat(timespec="seconds"), "personas": []}
    for p, kind in todo:
        print("== %s %s" % (p["id"], p["name"]), flush=True)
        try:
            result = run_persona(p, kind, portal, args.base, args.officer_password)
        except Exception as e:   # one broken persona must not lose the run
            result = {"id": p["id"], "kind": kind, "name": p["name"], "summary": p["summary"],
                      "why": p["why"], "error": str(e)[-500:], "passed": False, "checks": [],
                      "transcript": []}
        run["personas"].append(result)
        print("   PASS" if result["passed"] else "   FAIL", flush=True)
        for c in result["checks"]:
            print("     %s: %s" % (c["check"], "ok" if c["ok"] else "got " + c["got"]), flush=True)
        if result.get("error"):
            print("     error: " + result["error"], flush=True)
        with open(out_path, "w") as fh:
            json.dump(run, fh, indent=1, ensure_ascii=False)
    run["finished"] = datetime.now().isoformat(timespec="seconds")
    run["passed"] = 0
    for r in run["personas"]:
        if r["passed"]:
            run["passed"] += 1
    run["total"] = len(run["personas"])
    with open(out_path, "w") as fh:
        json.dump(run, fh, indent=1, ensure_ascii=False)
    print("\n%d / %d passed -> %s" % (run["passed"], run["total"], out_path))


if __name__ == "__main__":
    sys.exit(main())

"""The person, as the e2e run plays them: only through the throwaway service's API, as the web app does.

They send words to a space's Assistant (POST /api/action send, with a cid so a retry is the same message), read the
chat and the service's snapshot, answer the Assistant's cards (a hook ask's `answer`) and accept a Ready task. The
one thing a page does that isn't an API call is keeping a chat's "open on a page" flag fresh, so the Assistant's
question hook brings its cards to the page instead of its terminal (service/jobs.ts flags()): `watch()` does that."""
import json
import os
import secrets
import time
import urllib.error
import urllib.request


class Person:
    def __init__(self, port, token_file, app_home):
        self.port, self.token_file, self.app_home = port, token_file, app_home
        self.sent = []   # every send: {cid, chat, text, at, answer, state}

    def _token(self):
        with open(self.token_file) as f:
            return f.read().strip()

    def call(self, method, path, body=None, timeout=60):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
                                     headers={"Authorization": f"Bearer {self._token()}", "x-shepherdr": "1",
                                              "content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read().decode()
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
        try:
            return json.loads(raw)
        except ValueError:
            return {"error": raw[:300]}

    def state(self):
        return self.call("GET", "/api/state")

    def action(self, body):
        return self.call("POST", "/api/action", body)

    def add_space(self, folder, name=None):
        return self.call("POST", "/api/spaces", {"path": folder, **({"name": name} if name else {})}, timeout=120)

    def send(self, chat, text):
        """The person's message; -> its record. A cid makes a retry the same message (VISION promise 2)."""
        cid = "e2e-" + secrets.token_hex(6)
        rec = {"cid": cid, "chat": chat, "text": text, "at": time.time()}
        rec["answer"] = self.action({"type": "send", "chat": chat, "text": text, "cid": cid})
        self.sent.append(rec)
        return rec

    def send_state(self, cid):
        return self.action({"type": "send-state", "cid": cid})

    def chat(self, key, limit=60):
        return self.call("GET", f"/api/chat?chat={urllib.request.quote(key)}&limit={limit}")

    def answer(self, question, choice=None, other=None, answers=None):
        body = {"type": "answer", "question": question}
        if choice is not None:
            body["choice"] = choice
        if other is not None:
            body["other"] = other
        if answers is not None:
            body["answers"] = answers
        return self.action(body)

    def accept(self, task, folder):
        return self.action({"type": "accept", "task": task, "folder": folder})

    def watch(self, terminal):
        """Keeps the chat's open-on-a-page flag fresh (the hook asks a chat only while it is: ask-hook.sh, 15 s)."""
        d = os.path.join(self.app_home, "data", "chat-asks", "open")
        os.makedirs(d, exist_ok=True)
        f = os.path.join(d, terminal)
        with open(f, "a"):
            pass
        os.utime(f)

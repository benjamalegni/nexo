import hashlib
import hmac
import json
from contextlib import closing
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from nexo import app, logs


class LogPipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        database = patch.object(app, "DB", Path(tmp.name) / "db")
        database.start()
        self.addCleanup(database.stop)
        app.init()
        with closing(app.connect()) as db, db:
            self.key = logs.issue_key(db, "one", "api")
        server = app.ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.base = f"http://127.0.0.1:{server.server_port}"
        self.agent = app.new_link("one", "tester", self.base)
        self.other = app.new_link("two", "tester", self.base)

    def post(self, url, data, **headers):
        request = Request(url, json.dumps(data).encode(), {"Content-Type": "application/json", **headers})
        try:
            with urlopen(request) as response:
                return response.status, json.loads(response.read() or b'{}')
        except HTTPError as exc:
            with exc:
                return exc.code, json.load(exc)

    def ingest(self, path, data):
        return self.post(self.base + path, data, Authorization="Bearer " + self.key)

    def events(self, agent, query="*"):
        code, result = self.post(agent, {"jsonrpc":"2.0", "id":1, "method":"tools/call",
            "params":{"name":"search_logs","arguments":{"query":query}}})
        self.assertEqual(code, 200)
        return json.loads(result["result"]["content"][0]["text"])["events"]

    def test_generic_atomic_retry_isolation_and_rotation(self):
        data = {"service":"billing","message":"Timeout","id":"retry-1"}
        self.assertEqual(self.post(self.base+"/v1/logs", {"events":[data]})[0], 401)
        self.assertEqual(self.ingest("/v1/logs", {"events":[data, {}]})[0], 400)
        self.assertEqual(self.events(self.agent), [])
        for expected in (1, 0):
            self.assertEqual(self.ingest("/v1/logs", {"events":[data]})[1]["inserted"], expected)
        self.assertEqual(len(self.events(self.agent,"timeout")), 1)
        self.assertEqual(self.events(self.other), [])
        with closing(app.connect()) as db, db:
            logs.issue_key(db, "one", "api")
        self.assertEqual(self.ingest("/v1/logs", {"events":[data]})[0], 401)

    def test_loki_otlp_sentry_and_retention(self):
        with patch.object(logs,"MAX_STORED",2):
            self.assertEqual(self.ingest("/loki/api/v1/push", {"streams":[{"stream":{"job":"api"},
                "values":[["12345","first"]]}]})[0],204)
            self.assertEqual(self.ingest("/otlp/v1/logs", {"resourceLogs":[{"scopeLogs":[{"logRecords":[
                {"body":{"stringValue":"second"},"severityNumber":17}]}]}]}), (200,{}))
            body = {"action":"created","data":{"issue":{"project":{"slug":"api"},"title":"third"}}}
            sig = hmac.new(b"test",json.dumps(body).encode(),hashlib.sha256).hexdigest()
            with patch.dict("os.environ", NEXO_SENTRY_SECRET="test",NEXO_SENTRY_PROJECT="one"):
                self.assertEqual(self.post(self.base+"/webhooks/sentry",body)[0],401)
                self.assertEqual(self.post(self.base+"/webhooks/sentry",body,**{
                    "Sentry-Hook-Signature":sig,"Sentry-Hook-Resource":"issue"})[0],200)
            self.assertEqual([r["message"] for r in self.events(self.agent)],["created: third","second"])

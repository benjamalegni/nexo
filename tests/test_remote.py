import json
from pathlib import Path
import tempfile
import threading
import unittest
from contextlib import closing
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from nexo import app as nexo


class RemoteTest(unittest.TestCase):
    def test_scoped_links(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(nexo, "DB", Path(tmp)/"test.db"):
            nexo.init()
            with nexo.ThreadingHTTPServer(("127.0.0.1", 0), nexo.Handler) as server:
                threading.Thread(target=server.serve_forever, daemon=True).start()
                self.addCleanup(server.shutdown)
                base = f"http://127.0.0.1:{server.server_port}"
                ana, bob, other = [nexo.new_link(project, name, base) for project,name in
                                   [("team","ana"),("team","bob"),("other","ana")]]
                def rpc(url, method, **params):
                    msg = dict(jsonrpc="2.0", id=1, method=method, params=params)
                    with urlopen(Request(url, json.dumps(msg).encode(), {"Content-Type":"application/json"})) as r:
                        return json.load(r)["result"]
                def tool(url,name,**args):
                    return rpc(url,"tools/call",name=name,arguments=args)
                self.assertIn("capabilities", rpc(ana,"initialize"))
                self.assertEqual(len(rpc(ana,"tools/list")["tools"]), len(nexo.TOOLS))
                tool(ana,"start",title="Retry",scope="payments")
                result = tool(bob,"start",title="Checkout",scope="payments/ui")
                self.assertEqual(len(json.loads(result["content"][0]["text"])["overlaps"]),1)
                self.assertEqual(json.loads(tool(other,"context")["content"][0]["text"])["tasks"],[])
                self.assertTrue(tool(other,"context",project="team")["isError"])
                def value(url, name, **args):
                    return json.loads(tool(url, name, **args)["content"][0]["text"])
                recipient = value(bob, "members")["you"]
                task = value(ana, "context")["tasks"][0]["id"]
                message = value(ana, "mention", task=task, recipient=recipient, text="Check the retry test")["message"]
                self.assertEqual(value(bob, "context")["unread_mentions"], 1)
                self.assertEqual(value(bob, "inbox")["mentions"][0]["message"], message)
                self.assertTrue(tool(ana, "ack", message=message)["isError"])
                self.assertTrue(tool(other, "ack", message=message)["isError"])
                self.assertEqual(value(bob, "ack", message=message)["unread_mentions"], 0)
                self.assertTrue(value(ana, "context")["tasks"][0]["notes"][0]["read_at"])
                with closing(nexo.connect()) as db, db:
                    db.execute("DELETE FROM links WHERE hash=?", (nexo.digest(ana.rsplit("/",1)[1]),))
                with self.assertRaises(HTTPError) as err:
                    tool(ana,"context")
                self.assertEqual(err.exception.code,404)
                err.exception.close()

if __name__ == "__main__":
    unittest.main()

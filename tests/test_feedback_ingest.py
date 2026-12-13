import json
import tempfile
import unittest
from pathlib import Path

from app.hub import feedback_ingest as ingest


class FeedbackIngestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.marker = {"schema": 1, "project": "test-project", "revision": "a"*64}
        prototype = {"platform":"douyin", "account":"example", "role":"owned", "cohort":"organic",
                     "observed":"2026-12-10T10:00:00Z", "start":"2026-12-09T00:00:00Z",
                     "end":"2026-12-10T00:00:00Z", "kind":"fixture", "provenance":{"source":"demo"}}
        self.rows = [{**prototype,"definition":m,"value":v,"evidence":"metric-"+c*64}
                     for m,v,c in (("unique_viewers_window",2000,"1"),("new_follows_window",20,"2"))]

    def make(self, isolated=None):
        s=ingest.save(self.root,"01-snapshot",self.marker,
                      {"mode":"sample","records":self.rows,"isolated":isolated or []},"fixture")
        ingest.save(self.root,"02-transfer",self.marker,
                    {"status":"ready_for_ops","snapshot":s,"mode":"sample"},"fixture")
        return self.root/"02-transfer.md"

    def test_ops_turns_verified_evidence_into_reviewable_brief(self):
        path=self.make()
        result=ingest.run(path,self.root/"out")
        self.assertEqual(result["status"],"brief_ready_for_review")
        brief=ingest.envelope((Path(result["directory"])/"creative-brief.md").read_bytes(),
                              "creative-brief")["data"]
        self.assertEqual(brief["baseline"]["value"],10)
        self.assertEqual(brief["feedback"],result["feedback"])
        draft=ingest.envelope((Path(result["directory"])/"creative-draft.md").read_bytes(),
                              "creative-draft")["data"]
        self.assertEqual(draft["brief"],result["brief"])
        self.assertFalse(draft["publish"])
        self.assertEqual(ingest.run(path,self.root/"out"),result)

    def test_tamper_does_not_generate_feedback(self):
        path=self.make()
        snapshot=path.with_name("01-snapshot.md")
        snapshot.write_bytes(snapshot.read_bytes() + b'tampered')
        with self.assertRaises(ValueError):
            ingest.run(path,self.root/"out")
        self.assertFalse((self.root/"out").exists())

    def test_missing_denominator_does_not_generate_brief(self):
        self.rows[0]["value"]=None
        result=ingest.run(self.make(),self.root/"out")
        self.assertEqual(result["status"],"awaiting_evidence")
        self.assertIsNone(result["brief"])
        self.assertIsNone(result["draft"])

if __name__=="__main__":
    unittest.main()

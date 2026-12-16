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

class TargetTests(unittest.TestCase):
    setUp = FeedbackIngestTests.setUp
    make = FeedbackIngestTests.make

    # Exercise a complete verified handoff, not just the selection helper.
    def target(self):
        return {k: self.rows[0][k] for k in ingest.SCOPE}

    def add_store_and_older(self):
        viewers, follows = self.rows
        self.rows = [
            {**viewers, "account": "store", "value": 300, "evidence": "metric-" + "3"*64},
            {**follows, "account": "store", "value": 12, "evidence": "metric-" + "4"*64},
            {**viewers, "start": "2026-12-08T00:00:00Z", "end": "2026-12-09T00:00:00Z",
             "value": 100, "evidence": "metric-" + "5"*64},
            {**follows, "start": "2026-12-08T00:00:00Z", "end": "2026-12-09T00:00:00Z",
             "value": 30, "evidence": "metric-" + "6"*64},
            {**viewers, "value": 400}, {**follows, "value": 8},
        ]

    def test_exact_main_not_store_or_stale(self):
        target = self.target()
        self.add_store_and_older()
        path, out = self.make(), self.root/"out"
        result = ingest.run(path, out, target=target)
        data = ingest.envelope((Path(result["directory"])/"creative-brief.md").read_bytes(),
                               "creative-brief")["data"]
        self.assertEqual(data["baseline"]["value"], 20)
        self.assertEqual(data["target"], target)
        self.assertEqual(ingest.run(path, out, target=target), result)
        generic = ingest.run(path, out)
        self.assertEqual(generic["status"], "awaiting_evidence")
        self.assertNotEqual(generic["directory"], result["directory"])

    def test_missing_target_does_not_use_store_or_likes(self):
        target = self.target()
        self.add_store_and_older()
        self.rows[-1]["value"] = None
        self.rows += [{**self.rows[-2], "definition": "video_views_window", "evidence": "metric-" + "7"*64},
                      {**self.rows[-2], "definition": "video_likes_window", "value": 20,
                       "evidence": "metric-" + "8"*64}]
        result = ingest.run(self.make(), self.root/"out", target=target)
        self.assertEqual(result["status"], "awaiting_evidence")
        self.assertIsNone(result["brief"])
        self.assertIsNone(result["draft"])

    def test_ambiguous_sources_hold(self):
        target = self.target()
        self.rows += [{**row, "provenance": {"source": "other"}, "evidence": "metric-" + token*64}
                      for row, token in zip(self.rows, ("3", "4"))]
        result = ingest.run(self.make(), self.root/"out", target=target)
        analysis = ingest.envelope((Path(result["directory"])/"feedback.md").read_bytes(), "feedback")["data"]
        self.assertEqual(analysis["hold_reason"], "ambiguous_baseline")
        self.assertIsNone(result["brief"])

    def test_zero_follows_is_valid_and_invalid_window_refused(self):
        target = self.target()
        self.rows[1]["value"] = 0
        path = self.make()
        result = ingest.run(path, self.root/"out", target=target)
        brief = ingest.envelope((Path(result["directory"])/"creative-brief.md").read_bytes(),
                               "creative-brief")["data"]
        self.assertEqual(brief["baseline"]["value"], 0)
        with self.assertRaises(ValueError):
            ingest.run(path, self.root/"out", target={**target, "start": target["end"]})

if __name__=="__main__":
    unittest.main()

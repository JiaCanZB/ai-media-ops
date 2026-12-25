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


class TopicHandoffTests(unittest.TestCase):
    setUp = FeedbackIngestTests.setUp
    make = FeedbackIngestTests.make

    def packet(self, transfer, *, status="ready_for_ops", revision=None, evidence=None):
        snapshot = transfer.with_name("01-snapshot.md")
        topic = self.root / "topic"
        topic.mkdir()
        marker = {**self.marker, "revision": revision or self.marker["revision"]}
        fields = {"contract":"ai-media-topic-handoff/v1", "mode":"sample",
                  "snapshot":ingest.ref(snapshot.name, snapshot.read_bytes()),
                  "transfer":ingest.ref(transfer.name, transfer.read_bytes()), "winner":None}
        card = None
        if status == "ready_for_ops":
            fields["winner"] = {
                **{k: self.rows[0][k] for k in ingest.SCOPE},
                "topic_id":"topic-"+"c"*16, "title":"同一颗彩宝，如何拍清楚两个角度？",
                "angle":"用自有素材展示光线固定时的正侧面对比",
                "objective":ingest.GROWTH, "score":4.16,
                "evidence": evidence if evidence is not None else [r["evidence"] for r in self.rows],
            }
            radar = topic / "topic-radar.svg"
            radar.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg"/>')
            card = ingest.save(topic,"topic-card",marker,
                               {**fields, "radar":ingest.ref(radar.name, radar.read_bytes())},"fixture")
        ingest.save(topic,"topic-handoff",marker,{**fields,"status":status,"card":card},"fixture")
        return topic / "topic-handoff.md"

    def test_topic_brief_is_replayable_and_never_publishable(self):
        src = self.make()
        topic = self.packet(src)
        out = self.root / "out"
        r = ingest.run(src, out, topic_handoff=topic)
        self.assertEqual(r["status"], "brief_ready_for_review")
        self.assertEqual(ingest.run(src, out, topic_handoff=topic), r)
        draft = ingest.envelope((Path(r["directory"])/"creative-draft.md").read_bytes(),
                                "creative-draft")["data"]
        self.assertIn("自有素材", draft["shots"][1]["copy"])
        self.assertEqual(draft["topic"]["score"], 4.16)
        self.assertFalse(draft["publish"])
        self.assertNotEqual(ingest.run(src, out)["directory"], r["directory"])

    def test_topic_hold_generates_feedback_without_falling_back_to_draft(self):
        src = self.make()
        topic = self.packet(src, status="awaiting_evidence")
        r = ingest.run(src, self.root/"out", topic_handoff=topic)
        self.assertEqual(r["status"], "awaiting_evidence")
        self.assertIsNotNone(r["feedback"])
        self.assertIsNone(r["draft"])
        self.assertIsNone(r["brief"])

    def test_stale_topic_revision_cannot_generate_outputs(self):
        src = self.make()
        topic = self.packet(src, revision="b"*64)
        out = self.root/"out"
        with self.assertRaises(ValueError):
            ingest.run(src, out, topic_handoff=topic)
        self.assertFalse(out.exists())

    def test_tampered_radar_cannot_generate_outputs(self):
        src = self.make()
        topic = self.packet(src)
        topic.with_name("topic-radar.svg").write_bytes(b"<svg>tampered</svg>")
        out = self.root/"out"
        with self.assertRaises(ValueError):
            ingest.run(src, out, topic_handoff=topic)
        self.assertFalse(out.exists())

    def test_winner_cannot_omit_target_growth_evidence(self):
        src = self.make()
        topic = self.packet(src, evidence=[self.rows[0]["evidence"]])
        with self.assertRaises(ValueError):
            ingest.run(src, self.root/"out", topic_handoff=topic)

if __name__=="__main__":
    unittest.main()

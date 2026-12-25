import unittest
from app.hub.experiment import trigger,fit_audit,digest,transition
class CalibrationTest(unittest.TestCase):
    def setUp(self):
        self.scope={"platform":"douyin","account":"acct-"+"a"*40,"format":"vlog","cohort":"organic"}
        self.reports=[{"scope":self.scope,"content":str(i),"published":f"2026-12-0{i+1}T00:00:00Z","window":72,"error":-2} for i in range(3)]
    def test_same_direction_and_missing(self):
        self.assertTrue(trigger(self.reports,self.scope))
        self.reports[-1]["error"]=0
        self.assertFalse(trigger(self.reports,self.scope))
        self.reports[-1]["error"]=None
        self.assertFalse(trigger(self.reports,self.scope))
    def test_duplicates(self):
        with self.assertRaises(ValueError):trigger(self.reports+[self.reports[0]],self.scope)
    def test_small(self):
        self.assertEqual(fit_audit({"scope":self.scope,"rows":[],"audit":None})["status"],"hold_small_sample")
    def test_hold_with_no_trigger(self):
        weights=[25,20,20,20,15];key=digest({"scope":self.scope,"weights":weights})
        payload={"scope":self.scope,"reports":[],"calibration":{},"state":{"current":key,"previous":None,"versions":{key:weights},"used_datasets":[]},
                 "monitoring":{"scope":self.scope,"version":key,"windows":[]}}
        self.assertEqual(transition(payload)["current"],key)
        self.assertEqual(transition(payload)["status"],"hold_no_trigger")

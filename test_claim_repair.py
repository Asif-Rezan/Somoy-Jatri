import unittest
from unittest.mock import patch,Mock
import workflow as w
class ClaimRepairTests(unittest.TestCase):
 def test_ledger_rescue_is_audited_and_preserves_other_chapters(self):
  from islamic_content import SourceGroundingError
  topic={'claims':[{'id':'c1','text':'A sourced teaching','source_id':'s1'}]}
  scenes=[{'claim_ids':['c1']},{'claim_ids':['c1']}]
  with patch.object(w,'narration_batch',return_value=['bad']),patch.object(w,'claim_linked_repair',return_value='supported repair') as ledger,patch('islamic_content.audit_narration',side_effect=[SourceGroundingError(['chapter 1 unsupported']),SourceGroundingError(['chapter 1 unsupported']),None,None]) as audit:
   result,_=w.repair_grounded_chapters(['bad','approved'],['chapter_01','chapter_02'],scenes,topic,['chapter 1 unsupported'],110,Mock(),1)
  self.assertEqual(result,['supported repair','approved']);ledger.assert_called_once();self.assertEqual(audit.call_count,4)
 def test_unknown_claim_id_is_rejected_before_narration(self):
  def ask(*args):return {'sentences':[dict(claim_id='invented',sentence='This supplied sentence has enough ordinary words to fit inside the expected narration budget.') for _ in range(8)]}
  with self.assertRaises(Exception):w.claim_linked_repair([dict(id='c1',text='Source')],110,ask,[])

 def test_rejected_ledger_gets_feedback_then_must_pass_new_audit(self):
  from islamic_content import SourceGroundingError
  topic={'claims':[{'id':'c1','text':'A sourced teaching','source_id':'s1'}]}
  rejected=SourceGroundingError(['chapter 1 unsupported chronology'])
  with patch.object(w,'narration_batch',return_value=['bad']),patch.object(w,'claim_linked_repair',side_effect=['still bad','supported']) as ledger,patch('islamic_content.audit_narration',side_effect=[rejected,rejected,rejected,None]):
   result,review=w.repair_grounded_chapters(['bad'],['chapter_01'],[{'claim_ids':['c1']}],topic,['chapter 1 unsupported'],110,Mock(),1)
  self.assertEqual(result,['supported']);self.assertEqual(ledger.call_count,2)
  self.assertEqual(ledger.call_args.args[-1],rejected.issues)

 def test_new_issue_in_previously_unselected_chapter_is_repaired_and_audited(self):
  from islamic_content import SourceGroundingError
  topic={'claims':[{'id':'c1','text':'Source','source_id':'s1'}]}
  with patch.object(w,'narration_batch',side_effect=[['fixed first'],['fixed second']]) as write,patch('islamic_content.audit_narration',side_effect=[None,SourceGroundingError(['Chapter 2 unsupported']),None]):
   result,_=w.repair_grounded_chapters(['bad','missed'],['chapter_01','chapter_02'],[{'claim_ids':['c1']}]*2,topic,['Chapter 1 unsupported'],110,Mock(),1)
  self.assertEqual(result,['fixed first','fixed second']);self.assertEqual(write.call_count,2)

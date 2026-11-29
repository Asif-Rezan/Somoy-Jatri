import copy
import unittest
from unittest.mock import patch
import dynamic_topics as d

class ResearchTests(unittest.TestCase):
    def proposal(self):return {'subject':'A new sourced subject','question':'What changed here?','kind':'quran','urls':['https://quran.com/103']}
    def packet(self):
        return {'category':'Quran lessons','title_angle':'A fresh investigation','search_phrase':'Fresh subject','thumbnail_anchor':'hourglass','thumbnail_visual_story':'An hourglass beside an unlettered book in warm light','content_pillar':'time','investigation_question':'What does time teach?','visual_palette':['hourglass','book','light'],'hadith':[],
                'claims':[{'text':f'Supported test claim {i}','source_id':'s1','evidence_quote':f'Exact retrieved evidence statement number {i}.'} for i in range(12)]}
    def test_model_generates_topic_from_retrieved_evidence(self):
        packet=self.packet();text=' '.join(c['evidence_quote'] for c in packet['claims'])
        with patch.object(d,'source_text',return_value=text):
            answers=iter([self.proposal(),packet,{'approved':True,'issues':''}])
            topic=d.generate_topic(lambda *args:next(answers),[],'2026-11-29')
        self.assertTrue(topic['id'].startswith('ai-'))
        self.assertEqual(len(topic['claims']),12)
        self.assertNotIn('evidence_quote',topic['claims'][0])
    def test_invented_evidence_is_rejected_with_bounded_research(self):
        calls=[]
        def ask(prompt,budget,schema):
            calls.append(budget)
            return self.proposal() if budget==1200 else copy.deepcopy(self.packet())
        with patch.object(d,'source_text',return_value='Unrelated retrieved source text.'),self.assertRaises(d.TopicCatalogExhausted):
            d.generate_topic(ask,[],'2026-11-29')
        self.assertEqual(calls.count(1200),4)
    def test_untrusted_source_destinations_are_never_requested(self):
        for url in ['http://quran.com/103','https://127.0.0.1/','https://quran.com.evil.test/','https://user@quran.com/']:
            with patch.object(d.requests,'get') as get,self.assertRaises(ValueError):d.source_text(url)
            get.assert_not_called()
    def test_ai_metadata_is_regenerated_instead_of_static_description(self):
        from video_packaging import description_parts
        with self.assertRaisesRegex(ValueError,'static fallback disabled'):
            description_parts({'description_intro':'Too short','description_details':'Too short'},{'id':'ai-generated','search_phrase':'Fresh subject'})
    def test_safe_redirects_are_followed_and_external_redirects_blocked(self):
        from unittest.mock import MagicMock
        def response(status,location=None):
            result=MagicMock();result.__enter__.return_value=result
            result.status_code=status;result.headers={'Location':location} if location else {}
            result.iter_content.return_value=[b'<main>'+b'Verified English source text. '*30+b'</main>']
            return result
        with patch.object(d.requests,'get',side_effect=[response(301,'/en/al-asr'),response(200)]) as get:
            self.assertIn('Verified English',d.source_text('https://www.quran.com/al-asr'))
            self.assertEqual(get.call_args_list[1].args[0],'https://quran.com/en/al-asr')
        with patch.object(d.requests,'get',return_value=response(302,'http://127.0.0.1/')) as get,self.assertRaises(ValueError):
            d.source_text('https://quran.com/al-asr')
        self.assertEqual(get.call_count,1)

    def test_metadata_repair_keeps_verified_claims(self):
        packet=self.packet();claims=copy.deepcopy(packet['claims'])
        packet['search_phrase']='x'*70
        answers=iter([{'search_phrase':'Evidence about time','thumbnail_anchor':'hourglass','thumbnail_visual_story':'An hourglass glowing on the right beside a closed book'}])
        d.repair_metadata(lambda *args:next(answers),packet)
        self.assertEqual(d.metadata_errors(packet),[])
        self.assertEqual(packet['claims'],claims)

    def test_metadata_repair_is_bounded_and_reports_failed_constraint(self):
        packet=self.packet();packet['thumbnail_anchor']='missing object'
        with self.assertRaisesRegex(ValueError,'exact thumbnail_anchor'):
            d.repair_metadata(lambda *args:{k:packet[k] for k in d.METADATA['properties']},packet)

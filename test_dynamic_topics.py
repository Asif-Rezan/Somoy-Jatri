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

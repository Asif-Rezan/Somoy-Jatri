import copy
import unittest
from unittest.mock import patch
import dynamic_topics as d

class ResearchTests(unittest.TestCase):
    def proposal(self):return {'subject':'A new sourced subject','question':'What changed here?','kind':'quran','urls':['https://quran.com/103']}
    def packet(self):
        return {'category':'Quran lessons','title_angle':'A fresh investigation','search_phrase':'Fresh subject','thumbnail_anchor':'hourglass','thumbnail_visual_story':'An hourglass beside an unlettered book in warm light','content_pillar':'time','investigation_question':'What does time teach?','visual_palette':['hourglass','book','light'],'hadith':[],
                'claims':[{'text':f'Exact retrieved evidence statement number {i}.','source_id':'s1','evidence_quote':f'Exact retrieved evidence statement number {i}.'} for i in range(12)]}
    def test_model_generates_topic_from_retrieved_evidence(self):
        packet=self.packet();text=' '.join(c['evidence_quote'] for c in packet['claims'])
        with patch.object(d,'source_text',return_value=text),patch.object(d,'research_packet',return_value=packet):
            answers=iter([self.proposal(),{'approved':True,'issues':''}])
            topic=d.generate_topic(lambda *args:next(answers),[],'2026-11-29')
        self.assertTrue(topic['id'].startswith('ai-'))
        self.assertEqual(len(topic['claims']),12)
        self.assertNotIn('evidence_quote',topic['claims'][0])
    def test_invented_evidence_is_rejected_with_bounded_research(self):
        calls=[]
        def ask(prompt,budget,schema):
            calls.append(budget)
            return self.proposal() if budget==1200 else copy.deepcopy(self.packet())
        with patch.object(d,'source_text',return_value='Unrelated retrieved source text.'),patch.object(d,'research_packet',return_value=self.packet()),self.assertRaises(d.TopicCatalogExhausted):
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

    def test_repair_prompts_change_even_when_model_repeats_invalid_output(self):
        packet=self.packet();packet['thumbnail_anchor']='missing object';prompts=[]
        def ask(prompt,*args):
            prompts.append(prompt)
            return {k:packet[k] for k in d.METADATA['properties']}
        with self.assertRaises(ValueError):d.repair_metadata(ask,packet)
        self.assertEqual(len(set(prompts)),3)

    def test_batched_research_uses_retrieved_excerpts_and_bounded_prompts(self):
        source=' '.join('Verified source statement number '+str(i)+' about this historical subject.' for i in range(35))
        calls=[];count=0
        def ask(prompt,budget,schema):
            nonlocal count
            calls.append((len(prompt),budget))
            if 'subject' in schema['properties']:return self.proposal()
            if 'claims' in schema['properties']:
                count+=1
                return {'claims':[{'text':f'A distinct supported claim {count} number {i}', 'evidence_id':schema['properties']['claims']['items']['properties']['evidence_id']['enum'][i]} for i in range(schema['properties']['claims']['minItems'])]}
            return {k:v for k,v in self.packet().items() if k!='claims'}
        packet=d.research_packet(ask,self.proposal(),[{'id':f's{i}','text':source} for i in range(3)])
        self.assertEqual(len(packet['claims']),12)
        self.assertTrue(all(c['evidence_quote'] in source for c in packet['claims']))
        self.assertTrue(all(c['text']==c['evidence_quote'] for c in packet['claims']))
        self.assertNotIn('A distinct supported claim',str(packet['claims']))
        self.assertEqual(len(calls),5)
        self.assertTrue(all(length<16000 and budget<=1400 for length,budget in calls))

    def test_invalid_evidence_ids_are_retried_without_accepting_invented_quotes(self):
        text=' '.join('A documented historical statement number '+str(i)+'.' for i in range(20))
        calls=[]
        def ask(prompt,*args):
            calls.append(prompt)
            return {'claims':[{'text':'This claim cannot be traced to a source.', 'evidence_id':'invented'}]*4}
        with self.assertRaisesRegex(ValueError,'Insufficient distinct source'):
            d.research_packet(ask,self.proposal(),[{'id':'s1','text':text}])
        self.assertEqual(len(set(calls)),3)

    def test_source_network_retry_only_for_transient_failures(self):
        from unittest.mock import MagicMock
        unavailable=MagicMock(status_code=503);ready=MagicMock(status_code=200)
        with patch.object(d.requests,'get',side_effect=[d.requests.Timeout(),unavailable,ready]) as get,patch.object(d.time,'sleep'):
            self.assertIs(d.request_source('https://quran.com/103'),ready)
        self.assertEqual(get.call_count,3);unavailable.close.assert_called_once()
        missing=MagicMock(status_code=404)
        with patch.object(d.requests,'get',return_value=missing) as get:
            self.assertIs(d.request_source('https://quran.com/103'),missing)
        self.assertEqual(get.call_count,1)

    def test_metadata_grammar_requires_original_anchor_and_bounds_visual_length(self):
        packet=self.packet();packet['thumbnail_visual_story']='A different visual without the subject'
        def ask(prompt,budget,schema):
            self.assertEqual(schema['properties']['thumbnail_anchor']['enum'],['hourglass'])
            pattern=schema['properties']['thumbnail_visual_story']['pattern']
            import re
            self.assertIsNone(re.fullmatch(pattern,'A scene without the required object'))
            self.assertIsNone(re.fullmatch(pattern,'x'*66+'hourglass'))
            return {k:self.packet()[k] for k in d.METADATA['properties']}
        d.repair_metadata(ask,packet)
        self.assertEqual(d.metadata_errors(packet),[])

    def test_full_topic_path_uses_batched_research_and_evidence_review(self):
        text=' '.join('Retrieved evidence number '+str(i)+' describes a documented teaching.' for i in range(30))
        batch=0
        def ask(prompt,budget,schema):
            nonlocal batch
            fields=schema['properties']
            if 'subject' in fields:return self.proposal()
            if 'approved' in fields:return {'approved':True,'issues':''}
            if 'claims' in fields:
                batch+=1
                return {'claims':[{'text':f'Distinct supported teaching in batch {batch}, item {i}', 'evidence_id':schema['properties']['claims']['items']['properties']['evidence_id']['enum'][i]} for i in range(schema['properties']['claims']['minItems'])]}
            return {k:v for k,v in self.packet().items() if k!='claims'}
        with patch.object(d,'source_text',return_value=text):
            result=d.generate_topic(ask,[],'2026-11-30')
        self.assertEqual(batch,3)
        self.assertEqual(len(result['claims']),12)
        self.assertEqual(result['source_records'][0]['url'],d.canonical_source_url('https://quran.com/103'))

    def test_repeated_batch_retains_valid_claim_and_excludes_consumed_evidence(self):
        text=' '.join('Distinct retrieved evidence about historical event number '+str(i)+'.' for i in range(30))
        seen=[]
        def ask(prompt,budget,schema):
            fields=schema['properties']
            if 'subject' in fields:return self.proposal()
            if 'claims' not in fields:return {k:v for k,v in self.packet().items() if k!='claims'}
            ids=fields['claims']['items']['properties']['evidence_id']['enum']
            count=fields['claims']['minItems']
            if not seen:
                seen.append(ids[:]);return {'claims':[{'text':'A repeated but supported historical claim.', 'evidence_id':ids[0]}]*count}
            self.assertNotIn(seen[0][0],ids)
            seen.append(ids[:])
            return {'claims':[{'text':'A new supported historical claim for '+key, 'evidence_id':key} for key in ids[:count]]}
        result=d.research_packet(ask,self.proposal(),[{'id':'s1','text':text}])
        self.assertEqual(len(result['claims']),12)
        self.assertEqual(len({c['evidence_quote'] for c in result['claims']}),12)
        self.assertEqual(len(seen),4)

    def test_source_reader_prefers_article_body_over_navigation_and_footer(self):
        from unittest.mock import MagicMock
        body='Documented event in the Islamic historical record. '*20
        response=MagicMock();response.__enter__.return_value=response;response.status_code=200
        response.iter_content.return_value=[('<nav>Unrelated navigation</nav><main>'+body+'</main><footer>Donation and signup claims</footer>').encode()]
        with patch.object(d.requests,'get',return_value=response):text=d.source_text('https://quran.com/12')
        self.assertIn('Documented event',text)
        self.assertNotIn('navigation',text)
        self.assertNotIn('Donation',text)

    def test_duplicate_source_excerpts_are_not_counted_as_new_evidence(self):
        text=' '.join('Unique historical evidence number '+str(i)+'.' for i in range(12))
        excerpts=d.evidence_excerpts([{'id':'s1','text':text},{'id':'s2','text':text}])
        self.assertEqual(len(excerpts),12)

    def test_quran_numeric_reference_uses_publisher_full_chapter_api(self):
        from unittest.mock import MagicMock
        url=d.canonical_source_url('https://quran.com/33:4')
        self.assertEqual(url,'https://api.quran.com/api/v4/quran/translations/20?chapter_number=33&fields=verse_key')
        self.assertEqual(d.canonical_source_url('https://quran.com.evil.test/33'),'https://quran.com.evil.test/33')
        payload={'translations':[{'verse_key':f'33:{i}','text':f'A complete translated source statement number {i}.'} for i in range(1,20)]}
        import json
        response=MagicMock();response.__enter__.return_value=response;response.status_code=200
        response.iter_content.return_value=[json.dumps(payload).encode()]
        with patch.object(d.requests,'get',return_value=response):text=d.source_text(url)
        self.assertIn('33:19',text)
        self.assertNotIn('Sign in',text)

    def test_final_topic_is_chosen_from_extracted_evidence_before_packaging(self):
        source=' '.join('A supported documented fact number '+str(i)+'.' for i in range(30))
        seed=self.proposal();count=0
        def ask(prompt,budget,schema):
            nonlocal count
            if 'claims' in schema['properties']:
                self.assertNotIn(seed['subject'],prompt)
                count+=1
                ids=schema['properties']['claims']['items']['properties']['evidence_id']['enum']
                return {'claims':[{'text':'A supported documented factual claim for '+key,'evidence_id':key} for key in ids[:4]]}
            if 'subject' in schema['properties']:
                self.assertEqual(count,3)
                self.assertIn('evidence_quote',prompt)
                return {'subject':'An evidence-grounded new subject','question':'What do the sources establish?','kind':'quran'}
            return {k:v for k,v in self.packet().items() if k!='claims'}
        d.research_packet(ask,seed,[{'id':'s1','text':source}])
        self.assertEqual(seed['subject'],'An evidence-grounded new subject')

    def test_metadata_regex_escapes_metacharacters_without_escaping_spaces(self):
        import re
        for anchor in ['heart sealed','bronze-key','old (book)']:
            packet=self.packet();packet['thumbnail_anchor']=anchor
            def ask(prompt,budget,schema):
                pattern=schema['properties']['thumbnail_visual_story']['pattern']
                self.assertNotIn(r'\ ',pattern)
                self.assertIsNotNone(re.fullmatch(pattern,anchor+' beside a book'))
                return {'search_phrase':'An evidence grounded subject','thumbnail_anchor':anchor,
                    'thumbnail_visual_story':anchor+' beside an unlettered book in warm light'}
            d.repair_metadata(ask,packet)

    def test_exact_source_verification_does_not_depend_on_model_memory(self):
        packet=self.packet();text=' '.join(c['evidence_quote'] for c in packet['claims'])
        review=d.verify_provenance(packet,[{'id':'s1','url':'https://quran.com/6','text':text}])
        self.assertTrue(review['approved']);self.assertEqual(review['claims'],12)
        packet['claims'][0]['source_id']='s2'
        with self.assertRaisesRegex(ValueError,'matching retrieved evidence'):
            d.verify_provenance(packet,[{'id':'s1','text':text}])

    def test_paraphrase_or_added_interpretation_is_not_accepted_as_exact_evidence(self):
        packet=self.packet();text=' '.join(c['evidence_quote'] for c in packet['claims'])
        packet['claims'][0]['text']='An unsupported interpretation of a real quoted source.'
        with self.assertRaisesRegex(ValueError,'adds interpretation'):
            d.verify_provenance(packet,[{'id':'s1','text':text}])

    def test_insufficient_evidence_rejects_before_expensive_model_calls(self):
        ask=unittest.mock.Mock()
        text=' '.join('A short documented statement number '+str(i)+'.' for i in range(6))
        with self.assertRaisesRegex(ValueError,'Insufficient distinct source excerpts'):
            d.research_packet(ask,self.proposal(),[{'id':'s1','text':text}])
        ask.assert_not_called()

class RefinedSubjectHistoryTests(unittest.TestCase):
 def test_rejected_refined_subject_is_named_in_next_research_prompt(self):
  import hashlib,re
  subject='A published source theme';identity='ai-'+hashlib.sha256(re.sub(r'\W+',' ',subject.lower()).strip().encode()).hexdigest()[:24]
  prompts=[]
  def ask(prompt,*args):
   prompts.append(prompt)
   return dict(subject='New research seed '+str(len(prompts)),question='What changed?',kind='quran',urls=['https://quran.com/2'])
  def refine(ask,proposal,sources,**kwargs):proposal['subject']=subject;return {}
  with patch.object(d,'source_text',return_value='Retrieved evidence'),patch.object(d,'research_packet',side_effect=refine),self.assertRaises(d.TopicCatalogExhausted):
   d.generate_topic(ask,[dict(topic_id=identity,title='A different public title')],'2026-12-14')
  self.assertEqual(len(prompts),4)
  self.assertIn(subject,prompts[1]);self.assertIn('Previously published subject: '+subject,prompts[1])

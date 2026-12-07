"""Preparation recovery keeps an accepted story without weakening validation."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import long_video as lv


class StoryCheckpointTests(unittest.TestCase):
    def setUp(self):
        import islamic_content
        research=patch('dynamic_topics.generate_topic',return_value=islamic_content.catalog()[0])
        research.start()
        self.addCleanup(research.stop)

    def test_resume_saved_story_does_not_generate_another_episode(self):
        story = json.loads(Path('sample-story.json').read_text())
        store = MagicMock()
        store.load.side_effect = [{}, story, []]
        with tempfile.TemporaryDirectory() as directory, patch.object(lv, 'ROOT', Path(directory)), \
             patch('long_video.w.Store', return_value=store), \
             patch('long_video.w.make_story') as generate, \
             patch.dict('os.environ', {'GENERATE_FRESH_STORY': 'true', 'STORY_FILE': ''}):
            lv.stage_story()
            self.assertEqual(json.loads((Path(directory)/'story.json').read_text()), story)
            generate.assert_not_called()

    def test_invalid_checkpoint_is_not_silently_used_or_replaced(self):
        story = json.loads(Path('sample-story.json').read_text())
        story['fictional'] = True
        store = MagicMock()
        store.load.side_effect = [{}, story, []]
        with tempfile.TemporaryDirectory() as directory, patch.object(lv, 'ROOT', Path(directory)), \
             patch('long_video.w.Store', return_value=store), \
             patch('long_video.w.make_story') as generate, \
             patch.dict('os.environ', {'GENERATE_FRESH_STORY': 'true', 'STORY_FILE': ''}):
            with self.assertRaises(ValueError):
                lv.stage_story()
            generate.assert_not_called()
            store.save.assert_not_called()

    def test_new_story_is_checkpointed_before_narration(self):
        story = json.loads(Path('sample-story.json').read_text())
        store = MagicMock()
        store.load.side_effect = [{}, None, []]
        with tempfile.TemporaryDirectory() as directory, patch.object(lv, 'ROOT', Path(directory)), \
             patch('long_video.w.Store', return_value=store), \
             patch('long_video.w.make_story', return_value=copy.deepcopy(story)), \
             patch.dict('os.environ', {'GENERATE_FRESH_STORY': 'true', 'STORY_FILE': ''}):
            lv.stage_story()
            self.assertTrue(store.save.call_args.args[0].endswith('/staged-story.json'))
            self.assertEqual(store.save.call_args.args[1], story)

    def test_source_repair_and_packaging_retry_reuse_private_checkpoints(self):
        import workflow as w
        import islamic_content as c
        from unittest.mock import Mock
        story = json.loads(Path('sample-story.json').read_text())
        topic = story['evidence']
        saved = {}
        cache = Mock()
        cache.load.side_effect = lambda key, default: copy.deepcopy(saved.get(key, default))
        cache.save.side_effect = lambda key, value: saved.update({key: copy.deepcopy(value)})

        def request(endpoint, payload):
            properties = payload['response_format']['json_schema']['schema']['properties']
            if 'scenes' in properties:
                value = {key: story[key] for key in ('title', 'protagonist_name', 'character_description')}
                value['scenes'] = {f'chapter_{i:02}': {
                    key: scene[key] for key in ('summary', 'image_prompt', 'claim_ids')}
                    for i, scene in enumerate(story['scenes'], 1)}
            elif 'narrations' in properties:
                prompt = payload['messages'][0]['content']
                word = 'Corrected' if 'Rejected narration to revise' in prompt else 'Evidence'
                if word == 'Corrected':
                    self.assertIn('Chapter 1: unsupported detail', prompt)
                    self.assertEqual(list(properties['narrations']['properties']),
                                     [f'chapter_{i:02}' for i in range(1, 6)])
                text = ' '.join([word] * 109) + ' remains.'
                value = {'narrations': {key: text for key in properties['narrations']['properties']}}
            else:
                prompt = payload['messages'][0]['content']
                if '"chapter": 1,' in prompt and 'Corrected' not in prompt:
                    value = {'passed': False, 'issues': ['Chapter 1: unsupported detail']}
                else:
                    value = {'passed': True, 'issues': []}
            return {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(value)}}]}

        def package(outline, topic, ask):
            for key in ('title', 'description', 'tags', 'thumbnail_text', 'thumbnail_prompt'):
                outline[key] = story[key]

        with patch('islamic_content.catalog', return_value=[topic]), \
             patch.object(w, 'request_story', side_effect=request) as generate, \
             patch('video_packaging.request_package', side_effect=RuntimeError('packaging failed')):
            with self.assertRaisesRegex(RuntimeError, 'packaging failed'):
                w.make_story('2026-10-27', [], checkpoint=cache)
            self.assertEqual(generate.call_count, 11)
        with patch('islamic_content.catalog', return_value=[topic]), \
             patch.object(w, 'request_story', side_effect=AssertionError('Must resume')) as generate, \
             patch('video_packaging.request_package', side_effect=package):
            result = w.make_story('2026-10-27', [], checkpoint=cache)
            self.assertEqual(len(result['scenes']), 20)
            self.assertTrue(result['scenes'][0]['narration'].startswith('Corrected'))
            self.assertTrue(result['scenes'][5]['narration'].startswith('Evidence'))
            self.assertTrue(result['grounding_review']['passed'])
            generate.assert_not_called()

    def test_single_chapter_repair_preserves_approved_chapters_and_reaudits(self):
        import workflow as w
        from unittest.mock import Mock
        topic={'claims':[{'id':'c1','text':'A sourced teaching','source_id':'s1'}]}
        scenes=[{'claim_ids':['c1']} for _ in range(5)]
        parts=['approved '+str(i) for i in range(5)]
        with patch.object(w,'narration_batch',return_value=['repaired chapter']) as write,patch('islamic_content.audit_narration') as audit:
            repaired,review=w.repair_grounded_chapters(parts,[f'chapter_{i:02}' for i in range(6,11)],scenes,topic,['Chapter 8: unsupported negative assertion'],110,Mock(),6)
        self.assertEqual(repaired[:2],parts[:2]);self.assertEqual(repaired[3:],parts[3:])
        self.assertEqual(repaired[2],'repaired chapter')
        self.assertEqual(write.call_args.args[1],['chapter_08'])
        self.assertEqual(audit.call_count,5)
        self.assertEqual(audit.call_args_list[0].kwargs['first_chapter'],8)
        self.assertEqual(sorted(c.kwargs['first_chapter'] for c in audit.call_args_list),[6,7,8,9,10])
        self.assertTrue(all(len(c.args[0]['scenes'])==1 for c in audit.call_args_list))
        self.assertEqual(review['grounding_review']['scope'],'every-chapter-individually')

    def test_persistent_chapter_failure_never_bypasses_audit(self):
        import workflow as w
        from islamic_content import SourceGroundingError
        from unittest.mock import Mock
        with patch.object(w,'claim_linked_repair',return_value='still unsupported'),patch.object(w,'narration_batch',return_value=['still unsupported']) as write,patch('islamic_content.audit_narration',side_effect=SourceGroundingError(['Chapter 1: unsupported'])):
            with self.assertRaises(SourceGroundingError):
                w.repair_grounded_chapters(['bad'],['chapter_01'],[{'claim_ids':['c1']}],{'claims':[{'id':'c1','text':'source','source_id':'s1'}]},['Chapter 1: unsupported'],110,Mock(),1)
        self.assertEqual(write.call_count,2)

import unittest
from pathlib import Path
import yaml
from islamic_content import catalog, select_topic, TopicCatalogExhausted
from thumbnail_design import hook_layout

class TopicSafetyTests(unittest.TestCase):
    def test_used_catalog_is_a_specific_recoverable_condition(self):
        topics=catalog()
        with self.assertRaises(TopicCatalogExhausted):
            select_topic(topics,[{'topic_id':t['id']} for t in topics],'2026-11-29')

    def test_exhaustion_skips_rendering_and_upload_dependencies(self):
        jobs=yaml.safe_load(Path('.github/workflows/daily-upload.yml').read_text())['jobs']
        self.assertIn('steps.story.outputs.skipped',jobs['prepare']['outputs']['skipped'])
        self.assertIn('needs.prepare.outputs.skipped',jobs['images']['if'])
        self.assertEqual(jobs['finish']['needs'],['daily-slot','images'])
        for step in jobs['prepare']['steps']:
            if step.get('name') in ('Prepare narration and storyboard','Save preparation privately'):
                self.assertIn('steps.story.outputs.skipped',step['if'])

    def test_short_hooks_have_large_deterministic_letters(self):
        for text in ['WHY DOES TIME MATTER?','WHAT IS MISSING?','HOW DID WATER FLOW?']:
            lines,size=hook_layout(text)
            self.assertGreaterEqual(size,96)
            self.assertLessEqual(len(lines),3)

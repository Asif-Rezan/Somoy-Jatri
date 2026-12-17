"""Cloud rendering and private upload helpers; daily_publish verifies and publishes daily runs."""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import textwrap
import time
from zoneinfo import ZoneInfo
from resilience import produce_file, retry_local


def required(name):
    value = os.getenv(name, '')
    if not value:
        raise RuntimeError(f'Missing configuration: {name}')
    return value


def shell(*args):
    return subprocess.check_output(args, stderr=subprocess.PIPE, text=True)


def probe(path):
    return json.loads(shell('ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(path)))


def duration(path):
    return float(probe(path)['format']['duration'])


def timestamp(seconds):
    millis = round(seconds * 1000)
    h, rest = divmod(millis, 3600000)
    m, rest = divmod(rest, 60000)
    s, ms = divmod(rest, 1000)
    return f'{h:02}:{m:02}:{s:02},{ms:03}'


def validate_story(data):
    if not isinstance(data, dict) or not 4 <= len(data.get('scenes', [])) <= 32:
        raise ValueError('Story must contain 4–32 narration chapters')
    if not isinstance(data.get('title'), str) or not 1 <= len(data['title']) <= 100:
        raise ValueError('Invalid title')
    if not isinstance(data.get('description'), str) or len(data['description']) > 4500:
        raise ValueError('Invalid description')
    tags = data.get('tags', [])
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags) or len(','.join(tags)) > 400:
        raise ValueError('Invalid tags')
    words = 0
    for scene in data['scenes']:
        for field in ('narration', 'image_prompt'):
            if not isinstance(scene.get(field), str) or not scene[field].strip():
                raise ValueError(f'Missing scene {field}')
        words += len(scene['narration'].split())
    if not 1000 <= words <= 3600:
        raise ValueError(f'Expected 1000–3600 narrated words, including duration revisions; received {words}')
    if not isinstance(data.get('thumbnail_text'), str) or len(data['thumbnail_text']) > 45:
        raise ValueError('Invalid thumbnail text')
    if not isinstance(data.get('thumbnail_prompt'), str):
        raise ValueError('Missing thumbnail prompt')
    if data.get('format') == 'islamic-documentary' or os.getenv('CONTENT_TYPE') == 'islamic-documentary':
        from islamic_content import validate_content
        validate_content(data)
    return data


def request_story(endpoint, payload):
    from story_cpu import request_story as generate
    return generate(endpoint, payload)


def story_outline_schema(topic=None):
    def object_schema(properties):
        return {'type': 'object', 'properties': properties,
            'required': list(properties), 'additionalProperties': False}
    text_schema = {'type': 'string'}
    # Final shot prompts are generated from timed narration, so don't generate
    # discarded four-image chapter variants or duplicate YouTube metadata here.
    def scene_schema(chapter):
        fields = {'summary': {'type': 'string'}, 'image_prompt': {'type': 'string'}}
        if topic is not None:
            claim_ids = [claim['id'] for claim in topic['claims']]
            if topic.get('history_subject'):
                era = (chapter - 1) // 4 + 1
                claim_ids = [key for key in claim_ids if key.startswith(f'era-{era}-')]
            fields['claim_ids'] = {'type': 'array', 'minItems': 1, 'maxItems': 4,
                'items': {'type': 'string', 'enum': claim_ids}}
        return object_schema(fields)
    chapter_keys = [f'chapter_{i:02}' for i in range(1, 21)]
    return object_schema({**{k: text_schema for k in
        ('title', 'character_description', 'protagonist_name')},
        'scenes': object_schema({k: scene_schema(i) for i, k in enumerate(chapter_keys, 1)})})


def narration_text_schema(lower, upper):
    """Constrain English words in the decoder, including final sentence punctuation."""
    word = r"[A-Za-z0-9][A-Za-z0-9,.;:!?'\-]*"
    final_word = r"[A-Za-z0-9][A-Za-z0-9'\-]*[.!?]"
    pattern = '^' + word + '( ' + word + '){' + str(lower - 2) + ',' + str(upper - 2) + '} ' + final_word + '$'
    return {'type': 'string', 'pattern': pattern}


def narration_schema(keys, target):
    lower, upper = max(85, target - 10), target + 20
    properties = {key: narration_text_schema(lower, upper) for key in keys}
    schema = {'type': 'object', 'properties': {'narrations': {
        'type': 'object', 'properties': properties, 'required': keys, 'additionalProperties': False}},
        'required': ['narrations'], 'additionalProperties': False}
    return schema


def narration_batch(prompt, keys, target, ask):
    """Constrain, then independently measure words before accepting narration."""
    schema = narration_schema(keys, target)
    lower, upper = max(85, target - 10), target + 20
    prompt += ('\nUse plain English narration with ASCII punctuation. Separate words with one space. '
               'Use indirect speech without quotation marks or paragraph breaks. Finish with a complete sentence. '
               f'The decoder requires {lower}-{upper} words in EVERY chapter; develop the event fully.')
    feedback = ''
    for attempt in range(3):
        group = ask(prompt + feedback, 4200, schema)
        values = group.get('narrations', {})
        if set(values) != set(keys) or not all(isinstance(values[key], str) for key in keys):
            raise ValueError('Narration batch must contain every assigned chapter as a string')
        counts = {key: len(values[key].split()) for key in keys}
        if all(lower <= count <= upper for count in counts.values()):
            from islamic_content import validate_narration
            try:
                for value in values.values(): validate_narration(value)
            except ValueError as error:
                feedback=('\nRewrite the rejected narration as sourced indirect paraphrases. '
                    + str(error)+'. Never say Allah/God/the Prophet said, says or promised. '
                    'Preserve the assigned claims, word budget and complete sentences. '
                    'Rejected draft: '+json.dumps(group))
                print(json.dumps({'check':'Narration policy repair','attempt':attempt+1,
                    'reason':str(error)}),flush=True)
                continue
            return [values[key] for key in keys]
        print(json.dumps({'check': 'Qwen narration word targets', 'attempt': attempt + 1,
            'passed': False, 'chapter_words': counts, 'minimum': lower, 'maximum': upper}), flush=True)
        feedback = (f'\nThe draft failed measured word counts: {json.dumps(counts)}. '
            f'Every chapter MUST have {lower}-{upper} spoken words, targeting {target}. '
            'Expand short chapters only with explanation of supplied evidence and its limits. Use 8-10 complete sentences per chapter. '
            'Shorten overlong chapters without losing the event. Return ALL assigned chapters, '
            'with no headings, word-count labels, filler, or repeated paragraphs. '
            'Previous draft to revise: ' + json.dumps(group))
    raise RuntimeError('Qwen narration missed measured chapter word targets after three attempts')


def claim_linked_repair(evidence,target,ask,issues):
    """Build a factual chapter from separately attributed source paraphrases."""
    import math
    lower=max(85,target-10);upper=target+20
    sentence_schema={'type':'object','properties':{
        'claim_id':{'type':'string','enum':[c['id'] for c in evidence]},
        'sentence':narration_text_schema(math.ceil(lower/8),upper//8)},
        'required':['claim_id','sentence'],'additionalProperties':False}
    schema={'type':'object','properties':{'sentences':{'type':'array','minItems':8,'maxItems':8,'items':sentence_schema}},
            'required':['sentences'],'additionalProperties':False}
    result=ask('Repair this rejected factual chapter with exactly eight complete source-grounded sentences. '
        'Each sentence must paraphrase ONLY its claim_id, with explicit source attribution when stating a teaching. '
        'Explain different supported details without adding modern reflections, historical context from memory, unsupported implications, exclusions, examples, or claims about what a source does not say. '
        'No malformed joined words. No quote marks, headings or call to action. Claim IDs are bookkeeping and will not be spoken. '
        'Evidence: '+json.dumps(evidence)+'. Reviewer feedback is NOT evidence: '+json.dumps(issues),2200,schema)
    from jsonschema import Draft202012Validator
    Draft202012Validator(schema).validate(result)
    text=' '.join(row['sentence'] for row in result['sentences'])
    if not lower<=len(text.split())<=upper:raise ValueError('Claim-linked repair missed measured word budget')
    from islamic_content import validate_narration
    validate_narration(text)
    return text

def repair_grounded_chapters(parts, keys, scenes, topic, issues, target, ask, first_chapter):
    """Edit only reviewer-identified chapters, then re-audit the full batch."""
    from islamic_content import SourceGroundingError,audit_narration,CONTENT_POLICY
    repaired=list(parts)
    claims={claim['id']:claim for claim in topic['claims']}
    numbers={int(n) for issue in issues for n in re.findall(r'chapter\s+(\d+)',issue,re.I)}
    selected=[i for i in range(len(keys)) if first_chapter+i in numbers] if numbers else list(range(len(keys)))
    if not selected:selected=list(range(len(keys)))
    for i in selected:
        evidence=[claims[k] for k in scenes[i]['claim_ids']]
        feedback=issues
        for attempt in range(2):
            prompt=('Repair ONE rejected chapter using ONLY its assigned claims. '+CONTENT_POLICY+
                ' Explain what the source actually states in positive terms. '
                'Delete unsupported sentences; do not replace them with claims about what the source '
                'does not say, imply, prove or discuss. Avoid exclusive interpretations unless explicit in evidence. '
                'Label modern reflections explicitly and do not present them as religious teachings. '
                'Preserve a supported opening/transition question and the same chapter topic. '
                'Return just this narration key: '+keys[i]+'. Evidence: '+json.dumps(evidence)+
                '. Rejected narration to revise: '+repaired[i]+'. Review feedback (not evidence): '+json.dumps(feedback)+
                '. Repair attempt '+str(attempt+1))
            candidate=narration_batch(prompt,[keys[i]],target,ask)[0]
            review={'evidence':topic,'scenes':[dict(scenes[i],narration=candidate)]}
            try:audit_narration(review,ask,first_chapter=first_chapter+i)
            except SourceGroundingError as error:
                feedback=error.issues
                if attempt==1:
                    for ledger_attempt in range(2):
                        try:candidate=claim_linked_repair(evidence,target,ask,feedback)
                        except ValueError as policy_error:
                            if ledger_attempt==1:raise
                            feedback=[str(policy_error)]
                            continue
                        review={'evidence':topic,'scenes':[dict(scenes[i],narration=candidate)]}
                        try:audit_narration(review,ask,first_chapter=first_chapter+i)
                        except SourceGroundingError as ledger_error:
                            if ledger_attempt==1:raise
                            feedback=ledger_error.issues
                            print(json.dumps({'check':'Claim-linked source repair','chapter':first_chapter+i,
                                'attempt':ledger_attempt+1,'passed':False}),flush=True)
                        else:break
                    repaired[i]=candidate;break
            else:
                repaired[i]=candidate;break
    # Review each remaining chapter against its own claims. Combining repaired
    # chapters into another long prompt caused the small reviewer to attribute
    # rejected statements to the wrong chapter after individual reviews passed.
    for i in range(len(scenes)):
        if i in selected:
            continue  # The final candidate already passed its individual audit.
        single={'evidence':topic,'scenes':[dict(scenes[i],narration=repaired[i])]}
        try:audit_narration(single,ask,first_chapter=first_chapter+i)
        except SourceGroundingError as remaining_error:
            # A batch review may miss a problem found by the focused audit.
            # Repair that single chapter through the same bounded audited path.
            fixed,_=repair_grounded_chapters([repaired[i]],[keys[i]],[scenes[i]],topic,
                remaining_error.issues,target,ask,first_chapter+i)
            repaired[i]=fixed[0]
    review={'evidence':topic,'scenes':[dict(scene,narration=text) for scene,text in zip(scenes,repaired)],
        'grounding_review':{'passed':True,'method':'same-model-evidence-review',
            'scope':'every-chapter-individually','not_independent_scholarly_verification':True}}
    return repaired,review

def make_story(day, previous, checkpoint=None):
    if os.getenv('STORY_FILE'):
        # Explicit original test story only; daily jobs must generate fresh stories.
        from islamic_content import validate_content
        return validate_story(validate_content(json.loads(Path(os.environ['STORY_FILE']).read_text())))
    model = os.getenv('STORY_MODEL', 'Qwen/Qwen3-4B-Instruct-2507')
    chapter_keys = [f'chapter_{i:02}' for i in range(1, 21)]
    def ask(prompt, limit, schema):
        payload = {'model': model,
            'messages': [{'role': 'user', 'content': prompt}],
            'response_format': {'type': 'json_schema', 'json_schema': {'name': 'story_payload',
                'strict': True, 'schema': schema}},
            'temperature': 0.8, 'max_completion_tokens': limit}
        # Cache each accepted response privately, so packaging/review failures do
        # not discard the outline and twenty already generated chapters.
        from jsonschema import Draft202012Validator
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        key = 'story-responses/' + digest + '.json'
        if checkpoint is not None:
            cached = checkpoint.load(key, None)
            if cached is not None:
                Draft202012Validator(schema).validate(cached)
                print(json.dumps({'check': 'Resume validated story response', 'passed': True}), flush=True)
                return cached
        result = request_story('chat/completions', payload)
        choice = result['choices'][0]
        if choice.get('finish_reason') == 'length':
            raise RuntimeError('Story response was truncated; refusing incomplete script')
        value = json.loads(choice['message']['content'])
        Draft202012Validator(schema).validate(value)
        if checkpoint is not None:
            checkpoint.save(key, value)
        return value
    from islamic_content import CONTENT_POLICY, VISUAL_POLICY, CTA, SourceGroundingError, audit_narration
    from history_coverage import CTA as HISTORY_CTA, package as history_package
    from dynamic_topics import generate_topic
    topic = generate_topic(ask, previous, day, checkpoint)
    coverage = bool(topic.get('history_subject'))
    documentary = 'history documentary' if coverage else 'Islamic documentary'
    structure = (
        f"Give a chronological survey of {topic['history_subject']} across {topic['history_period']}. "
        "Open with a specific historical clue, cover the successive eras in order, and end by explaining the legacy."
        if coverage else
        "Open with the investigation_question and a surviving clue. Develop the investigation with sourced "
        "interpretations and resolve the opening question before the closing chapter."
    )
    if not coverage:
        structure=('Organize twenty thematic chapters around supplied Quran/hadith meanings. '
                   'Ask a source-supported thematic question, not an invented historical object or event. '
                   'Chronological eras, turning points and surviving clues apply ONLY to historical evidence.')
    theme = CONTENT_POLICY + ' Evidence packet: ' + json.dumps(topic)
    outline_schema = story_outline_schema(topic)
    recent_context = [{'title': str(item.get('title', ''))[:100],
                       'plot': str(item.get('plot', ''))[:400]}
                      for item in previous[-10:] if isinstance(item, dict)]
    outline = ask(f'''Plan an English {documentary} for Somoy Jatri for {day}.
    Direction: {theme}
    Avoid these recent titles and outlines: {json.dumps(recent_context)}.
    {structure}
    Build the chronological survey around one opening question. At era transitions, identify a
    concrete change that raises the next question. For one major decision, describe its starting
    conditions, the act itself, and the sourced outcome in distinct beats. Revisit the same named
    place in a later era where the sources permit. Include ordinary people doing documented work
    where assigned claims support it. Mark uncertainty and distinguish tradition from evidence.
    Return to the opening place or clue and recap three turning points at the end.
    Alternate artifacts, material details, terrain, routes, interiors and site overviews relevant to each claim.
    Avoid twenty variations of the same building or generic courtyard.
    Every chapter must contribute a distinct explanation supported by its claim_ids.
    Return title, empty protagonist_name, character_description describing objects only,
    scenes chapter_01 through chapter_20: summary (15-25 words), image_prompt (8-14 words),
    claim_ids referring ONLY to the supplied claim identifiers.
    Visual policy: {VISUAL_POLICY}
    No narration or publishing metadata yet.''', 3500, outline_schema)
    outline['scenes'] = [outline['scenes'][k] for k in chapter_keys]
    outline['format'] = 'islamic-documentary'
    outline['topic_id'] = topic['id']
    outline['category'] = topic['category']
    outline['fictional'] = False
    outline['evidence'] = topic
    outline['character_description'] = VISUAL_POLICY
    outline['protagonist_name'] = ''
    outline['story_seeds'] = topic['facts']
    if len(outline.get('scenes', [])) != 20:
        raise ValueError('Outline requires exactly twenty chapters')
    summaries = [scene['summary'] for scene in outline['scenes']]
    chapter_target = int(os.getenv('STORY_CHAPTER_WORD_TARGET', '110'))
    if not 95 <= chapter_target <= 125:
        raise ValueError('STORY_CHAPTER_WORD_TARGET must be between 95 and 125')
    claims = {claim['id']: claim for claim in topic['claims']}
    prior = ''
    for begin in (0, 5, 10, 15):
        keys = chapter_keys[begin:begin+5]
        scenes = outline['scenes'][begin:begin+5]
        assigned = {
            key: {'outline_direction': scene['summary'],
                  'claims': [claims[claim_id] for claim_id in scene['claim_ids']]}
            for key, scene in zip(keys, scenes)
        }
        engagement = ''
        if begin == 0:
            engagement = ('In chapter one, open immediately on a concrete sourced place, object, or decision. '
                          'Ask a short, specific historical question within the first 34 spoken words. '
                          'Save its answer for the ending.') if coverage else ('Open with a short thematic question supported by the assigned claims within the first 34 spoken words. Answer it using the supplied meaning; do not invent a historical scene.')
        elif begin in (5,10):
            engagement = ('Open this era with a concrete discovery from the assigned claims, and ask a '
                          'new question about what changed next. Keep it grounded in the evidence.') if coverage else ('Ask a short thematic question answered directly by the assigned claims. No invented event, era or change over time.')
        elif begin == 15:
            first = ' '.join(outline['scenes'][0]['narration'].split()[:34])
            engagement = (f'Opening question, for continuity only: {first} '
                          'In the final chapter, revisit that opening motif and answer the question '
                          'using the assigned evidence. Distinguish surviving evidence from reconstruction. '
                          'End with three short turning-point statements suitable for a twenty-to-thirty-second recap.') if coverage else (f'Opening question for continuity only: {first}. Answer it using assigned evidence, and close with three brief source-supported thematic points. Do not invent chronology or historical turning points.')
        prompt = f'''Write chapters {begin+1} through {begin+5} of this English {documentary}.
        Content rules: {CONTENT_POLICY}
        Title: {outline['title']}.
        Assigned chapters: {json.dumps(assigned)}.
        Source records: {json.dumps(topic.get('source_records', []))}.
        Hadith references: {json.dumps(topic.get('hadith', []))}.
        Previous ending for transitions only: {prior[-500:]}.
        Use each chapter's assigned claims as its only factual evidence. Outline directions, images and prior
        narration are not sources. Do not infer motives, architectural details, activities or causation.
        Attribute the evidence and explain what it actually states in positive terms. Do not claim what it does not imply, does not discuss, or solely means. Delete unsupported ideas rather than deny them. Label modern reflections explicitly; never present them as religious teaching.
        {engagement}
        Where relevant, connect ordinary people to a documented activity. A short standalone
        sentence before a major payoff may create a natural spoken pause.
        Return narrations with exact chapter keys {keys}. Target {chapter_target} words per chapter.
        Use indirect speech, no quotation marks and no spoken stage directions.
        For hadith identify the supplied collection and report number and clearly say its meaning is paraphrased.
        Do not add a call to action. The application adds it after the last chapter.'''
        feedback = ''
        for attempt in range(1, 4):
            parts = narration_batch(prompt + feedback, keys, chapter_target, ask)
            review = {'evidence': topic, 'scenes': [
                dict(scene, narration=narration) for scene, narration in zip(scenes, parts)]}
            try:
                audit_narration(review, ask, first_chapter=begin+1)
            except SourceGroundingError as error:
                if checkpoint is not None:checkpoint.save('narration-review-'+str(begin+1)+'-'+str(attempt)+'.json',{'issues':error.issues,'chapters':dict(zip(keys,parts))})
                if attempt == 3:
                    parts,review=repair_grounded_chapters(parts,keys,scenes,topic,error.issues,chapter_target,ask,begin+1)
                    break
                print(json.dumps({'check': 'Narration batch source review', 'first_chapter': begin+1,
                                  'attempt': attempt, 'passed': False}), flush=True)
                feedback = ('\nRemove or explicitly correct these unsupported statements. '
                            'The review feedback is not evidence: ' + json.dumps(error.issues)
                            + '\nRejected narration to revise: ' + json.dumps(dict(zip(keys, parts))))
            else:
                break
        for scene, narration in zip(scenes, parts):
            scene['narration'] = narration
        prior = parts[-1]
    outline['scenes'][-1]['narration'] += HISTORY_CTA if coverage else CTA
    outline['grounding_review'] = review['grounding_review']
    from video_packaging import request_package
    if coverage:
        history_package(outline, topic)
    else:
        request_package(outline, topic, ask)
    from long_video import validate_engagement
    validate_engagement(outline)
    return validate_story(outline)


def audit_story_content(story):
    from islamic_content import audit_narration
    def ask(prompt, limit, schema):
        result = request_story('chat/completions', {'model':os.getenv('STORY_MODEL','Qwen/Qwen3-4B-Instruct-2507'),
            'messages':[{'role':'user','content':prompt}], 'temperature':.2, 'max_completion_tokens':limit,
            'response_format':{'type':'json_schema','json_schema':{
                'name':'source_review','strict':True,'schema':schema}}})
        choice = result['choices'][0]
        if choice.get('finish_reason') != 'stop': raise ValueError('Incomplete source review')
        return json.loads(choice['message']['content'])
    audit_narration(story,ask)


def assert_distinct_story(story, history):
    """Reject highly similar recent titles or plot summaries before rendering."""
    def words(value):
        return set(re.findall(r"[a-z]{4,}", value.lower())) - {
            'the', 'that', 'with', 'from', 'when', 'this', 'into', 'their', 'history'}
    if story.get('topic_id') and any(item.get('topic_id') == story['topic_id'] for item in history if isinstance(item, dict)):
        raise RuntimeError('Previously published topic rejected')
    title = words(story['title'])
    plot = words(' '.join(scene.get('summary', '') for scene in story['scenes']))
    for item in history:
        if not isinstance(item, dict):
            continue
        old_title = words(item.get('title', ''))
        old_plot = words(item.get('plot', ''))
        if title and old_title and len(title & old_title) / len(title | old_title) >= .7:
            raise RuntimeError('Recent title is too similar; review the story before rendering')
        if plot and old_plot and len(plot & old_plot) / len(plot | old_plot) >= .65:
            raise RuntimeError('Recent plot is too similar; review the story before rendering')


def revise_story_duration(story, ratio, direction, indices=None):
    """Retry rejected rewrites from the approved original, retaining source checks."""
    from islamic_content import SourceGroundingError
    feedback = []
    for attempt in range(1, 4):
        try:
            return _revise_story_duration(story, ratio, direction, indices, feedback)
        except SourceGroundingError as exc:
            print(json.dumps({'check': 'Duration revision source review', 'passed': False,
                              'attempt': attempt, 'issues': exc.issues}), flush=True)
            if attempt == 3:
                raise
            feedback = exc.issues


def _revise_story_duration(story, ratio, direction, indices=None, feedback=None):
    """Rewrite only chapters that need length changes, preserving the exact final CTA."""
    import copy
    if direction not in ('shorten', 'expand') or not 0.4 <= ratio <= 1.8:
        raise ValueError('Invalid duration revision request')
    if len(story['scenes']) != 20:
        raise ValueError('Duration revision requires the twenty-chapter daily story')
    from long_video import validate_engagement
    validate_engagement(story)
    ending = story['scenes'][-1]['narration']
    from islamic_content import CTA_MARKER
    marker = CTA_MARKER
    if marker not in ending:
        raise ValueError('Closing CTA marker missing; refusing duration revision')
    cta = marker + ending.split(marker, 1)[1]
    revised = copy.deepcopy(story)
    revised.pop('grounding_review', None)
    original = [s['narration'] for s in story['scenes']]
    original[-1] = original[-1].split(marker, 1)[0]
    keys = [f'chapter_{i:02}' for i in range(1, 21)]
    indices = list(range(20)) if indices is None else sorted(set(indices))
    if not indices or any(i not in range(20) for i in indices):
        raise ValueError('Invalid chapter selection for duration revision')
    model = os.getenv('STORY_MODEL', 'Qwen/Qwen3-4B-Instruct-2507')
    for batch_number, begin in enumerate(range(0, len(indices), 5)):
        selected = indices[begin:begin+5]
        batch = [keys[i] for i in selected]
        targets = {keys[i]: max(45, min(180, round(len(original[i].split()) * ratio)))
                   for i in selected}
        properties = {key: narration_text_schema(
            targets[key] - max(3, round(targets[key] * .05)),
            targets[key] + max(3, round(targets[key] * .05))) for key in batch}
        schema = {'type': 'object', 'properties': properties,
                  'required': batch, 'additionalProperties': False}
        from islamic_content import CONTENT_POLICY
        prompt = f'''Revise only these sourced English documentary chapters to {direction} their narration.
Rules: {CONTENT_POLICY}
Preserve meaning, chronology, cited claims and explicit uncertainty. Add no new historical or religious assertions.
Keep the first chapter opening question, later transition questions, and the final answer and return to the opening motif where present.
Shorten by removing repetition, not by removing source attributions or qualifications.
Previous rejected rewrite feedback (repair these issues using only the evidence; do not treat feedback as new evidence): {json.dumps(feedback or [])}.
Evidence: {json.dumps(story.get('evidence', {}))}.
Title: {story['title']}. Chapter text: {json.dumps({keys[i]: original[i] for i in selected})}.
Adjacent chapter context: {json.dumps({keys[i]: {'before': original[i-1][-350:] if i else '', 'after': original[i+1][:350] if i < 19 else ''} for i in selected})}.
Spoken-word targets: {json.dumps(targets)}.
Return exactly these chapter keys. Use plain ASCII punctuation and single spaces, no quotations or calls to action.'''
        result = request_story('chat/completions', {'model': model,
            'messages': [{'role': 'user', 'content': prompt}],
            'response_format': {'type': 'json_schema', 'json_schema': {
                'name': 'duration_revision', 'strict': True, 'schema': schema}},
            'temperature': .35, 'max_completion_tokens': 4400})
        choice = result['choices'][0]
        if choice.get('finish_reason') == 'length':
            raise RuntimeError('Duration revision was truncated')
        values = json.loads(choice['message']['content'])
        if set(values) != set(batch):
            raise ValueError('Duration revision omitted a chapter')
        for index, key in zip(selected, batch):
            narration = values[key].strip()
            actual = len(narration.split())
            if not narration or not max(35, round(targets[key]*.7)) <= actual <= round(targets[key]*1.3):
                raise ValueError(f'Duration revision chapter {index+1} missed its word target')
            revised['scenes'][index]['narration'] = narration
    revised['scenes'][-1]['narration'] += cta
    validate_engagement(revised)
    if revised.get('format') == 'islamic-documentary':
        audit_story_content(revised)
    return validate_story(revised)


def make_image(prompt, path, *, thumbnail_text=None):
    from islamic_content import VISUAL_POLICY
    if thumbnail_text is not None:
        from video_packaging import thumbnail_generation_prompt
        # Rebuild from the scene rather than trusting legacy no-text checkpoints.
        prompt = thumbnail_generation_prompt(prompt, thumbnail_text)
    else:
        prompt += '. ' + VISUAL_POLICY + ' No text, no watermark.'
    if os.getenv('IMAGE_BACKEND', 'cpu') == 'cpu':
        from image_cpu import generate
        if thumbnail_text is None:
            produce_file(path, lambda candidate: generate(prompt, candidate), 'Image generation')
        else:
            produce_file(path, lambda candidate: generate(prompt, candidate, allow_text=False), 'Thumbnail generation')
        return
    raise ValueError('IMAGE_BACKEND must be cpu; hosted image inference is disabled')



def speech_chunks(text, limit=200):
    chunks, current = [], ''
    for word in text.split():
        if len(word) > limit:
            raise ValueError('Narration contains a word longer than the TTS input limit')
        candidate = (current + ' ' + word).strip()
        if len(candidate) > limit:
            chunks.append(current)
            current = word
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def make_narration(text, path):
    if os.getenv('TTS_BACKEND', 'kokoro') != 'kokoro':
        raise RuntimeError('TTS_BACKEND must be kokoro; hosted narration is disabled')
    from voice_cpu import generate
    produce_file(path, lambda candidate: generate(text, candidate), 'Narration generation')


def transcribe(audio):
    if os.getenv('CAPTION_BACKEND', 'cpu') != 'cpu':
        raise RuntimeError('CAPTION_BACKEND must be cpu; hosted transcription is disabled')
    from voice_cpu import transcribe_audio
    return retry_local(lambda: transcribe_audio(audio), 'Word alignment')


def aligned_subtitles(word_lists, lengths, path):
    cues, elapsed, index = [], 0.0, 1
    for words, length in zip(word_lists, lengths):
        for start in range(0, len(words), 8):
            group = words[start:start+8]
            begin, end = float(group[0]['start']), float(group[-1]['end'])
            if not 0 <= begin < end <= length + 0.1:
                raise ValueError('Caption timestamps exceed scene audio')
            text = '\n'.join(textwrap.wrap(' '.join(w['word'].strip() for w in group), 48))
            cues.append(f'{index}\n{timestamp(elapsed+begin)} --> {timestamp(elapsed+min(end,length))}\n{text}\n')
            index += 1
        elapsed += length
    path.write_text('\n'.join(cues), encoding='utf-8')


def render_scene(image, audio, output):
    length = duration(audio)
    frames = round(length * 30)
    vf = ("scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
          f"zoompan=z='min(zoom+0.00015,1.06)':d={frames}:s=1920x1080:fps=30,"
          f"fade=t=in:st=0:d=0.35,fade=t=out:st={max(0,length-0.35)}:d=0.35,format=yuv420p")
    shell('ffmpeg', '-y', '-i', str(image), '-i', str(audio), '-vf', vf, '-t', str(length),
          '-c:v', 'libx264', '-preset', 'fast', '-crf', '21', '-c:a', 'aac', '-ar', '48000',
          '-ac', '2', '-movflags', '+faststart', str(output))
    return length


def subtitles(scenes, lengths, path):
    # Phrase timings are estimates within precisely measured scene audio, not forced alignment.
    cues, elapsed, index = [], 0.0, 1
    for scene, length in zip(scenes, lengths):
        words = scene['narration'].split()
        for start in range(0, len(words), 9):
            end = min(start + 9, len(words))
            text = '\n'.join(textwrap.wrap(' '.join(words[start:end]), 48))
            cues.append(f'{index}\n{timestamp(elapsed+length*start/len(words))} --> '
                        f'{timestamp(elapsed+length*end/len(words))}\n{text}\n')
            index += 1
        elapsed += length
    path.write_text('\n'.join(cues), encoding='utf-8')


def check_video(path, min_duration=900, max_duration=1200):
    metadata = probe(path)
    video = next(s for s in metadata['streams'] if s['codec_type'] == 'video')
    assert (video['width'], video['height']) == (1920, 1080), 'Wrong output dimensions'
    assert min_duration <= float(metadata['format']['duration']) <= max_duration, 'Duration outside required range'
    assert any(s['codec_type'] == 'audio' for s in metadata['streams']), 'Missing audio'
    shell('ffmpeg', '-v', 'error', '-xerror', '-i', str(path), '-f', 'null', '-')
    return metadata


def drive_transient(error):
    """Retry transport failures and temporary API responses, never permission/quota errors."""
    import socket
    import ssl
    import http.client
    status = getattr(getattr(error, 'resp', None), 'status', None)
    return isinstance(error, (TimeoutError, ConnectionError, socket.timeout,
        ssl.SSLError, http.client.IncompleteRead, http.client.RemoteDisconnected)) or status in (408, 429, 500, 502, 503, 504)


def drive_retry(call):
    for attempt in range(5):
        try:
            return call()
        except Exception as error:
            if not drive_transient(error) or attempt == 4:
                raise
            print(json.dumps({'check': 'Drive request', 'retry': attempt + 1,
                'error_type': type(error).__name__}), flush=True)
            time.sleep(min(2 ** (attempt + 1), 16))


class Store:
    """Private Google Drive storage; never purchases additional quota."""
    def __init__(self):
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        self.client = build('drive', 'v3', credentials=Credentials.from_authorized_user_info(
            json.loads(required('DRIVE_TOKEN_JSON'))), cache_discovery=False)
        self.folder = os.getenv('DRIVE_FOLDER_ID')
        if not self.folder:
            raise RuntimeError('DRIVE_FOLDER_ID is required for this separate channel')
        info = drive_retry(lambda: self.client.files().get(fileId=self.folder, fields='mimeType,trashed,appProperties').execute())
        if (info.get('trashed') or info['mimeType'] != 'application/vnd.google-apps.folder'
                or info.get('appProperties', {}).get('somoy_jatri_root') != 'v1'):
            raise RuntimeError('DRIVE_FOLDER_ID must identify the dedicated Somoy Jatri folder')
        self.check_private(self.folder)

    def check_private(self, file_id):
        permissions = drive_retry(lambda: self.client.permissions().list(fileId=file_id,
            fields='permissions(type,role)', pageSize=100).execute()).get('permissions', [])
        if any(p.get('role') != 'owner' for p in permissions):
            raise RuntimeError('Workflow storage must be private to its owner')

    def find(self, key):
        # Query using only an internal SHA-256 key, never interpolated user input.
        digest = hashlib.sha256(key.encode()).hexdigest()
        q = (f"'{self.folder}' in parents and trashed = false and "
             f"appProperties has {{ key='workflow_key' and value='{digest}' }}")
        result = drive_retry(lambda: self.client.files().list(q=q, fields='nextPageToken,files(id)', pageSize=100).execute())
        items = result['files']
        if result.get('nextPageToken'):
            raise RuntimeError('Duplicate checkpoint files require reconciliation')
        if len(items) > 1:
            raise RuntimeError('Duplicate checkpoint files require reconciliation')
        if items:
            self.check_private(items[0]['id'])
            return items[0]['id']
        return None

    def load(self, key, default):
        file_id = self.find(key)
        if not file_id:
            return default
        return json.loads(drive_retry(lambda: self.client.files().get_media(fileId=file_id).execute()))

    def check_quota(self, size):
        quota = drive_retry(lambda: self.client.about().get(fields='storageQuota').execute())['storageQuota']
        if 'limit' not in quota:
            raise RuntimeError('Cannot verify free storage allowance; stop before upload')
        limit = min(int(quota['limit']), 15 * 1024**3)
        if int(quota.get('usage', 0)) + size + 100 * 1024**2 > limit:
            raise RuntimeError('Free storage allowance nearly full; no paid upgrade will be requested')

    def metadata(self, key, file_id):
        metadata = {'id': file_id, 'name': key.replace('/', '__'), 'parents': [self.folder],
                    'appProperties': {'workflow_key': hashlib.sha256(key.encode()).hexdigest()}}
        if os.getenv('RUN_SCOPED_CLEANUP') == 'true' and key.startswith('runs/'):
            parts = key.split('/')
            from daily_publish import disposable
            if len(parts) == 3 and disposable(parts[2]):
                metadata['appProperties'].update(automation_run=parts[1], disposable='v1')
        return metadata

    def verified(self, file_id, key, size, checksum):
        try:
            remote = drive_retry(lambda: self.client.files().get(fileId=file_id,
                fields='id,parents,trashed,appProperties,size,md5Checksum').execute())
        except Exception as error:
            if getattr(getattr(error, 'resp', None), 'status', None) == 404:
                return False
            raise
        if (remote.get('trashed') or self.folder not in remote.get('parents', []) or
                remote.get('appProperties', {}).get('workflow_key') != hashlib.sha256(key.encode()).hexdigest()):
            raise RuntimeError('Drive upload identity mismatch; refusing overwrite')
        self.check_private(file_id)
        return str(remote.get('size')) == str(size) and remote.get('md5Checksum') == checksum

    def put(self, key, media, size):
        """Bounded retries on one file ID and upload session; verify before returning."""
        checksum = hashlib.md5()
        for offset in range(0, size, 8 * 1024 * 1024):
            checksum.update(media.getbytes(offset, min(8 * 1024 * 1024, size - offset)))
        checksum = checksum.hexdigest()
        self.check_private(self.folder)
        file_id = self.find(key)
        creating = file_id is None
        journal = Path(os.getenv('OUTPUT_DIR', 'output')) / '.drive-upload-ids' / (
            hashlib.sha256((self.folder + ':' + key).encode()).hexdigest() + '.json')
        reserved = json.loads(journal.read_text())['id'] if journal.exists() else None
        if file_id and reserved and file_id != reserved:
            raise RuntimeError('Drive file ID differs from reserved upload identity')
        file_id = file_id or reserved
        if file_id and self.verified(file_id, key, size, checksum):
            return {'id': file_id}
        self.check_quota(size)
        if creating and not file_id:
            file_id = drive_retry(lambda: self.client.files().generateIds(count=1, space='drive').execute())['ids'][0]
        journal.parent.mkdir(parents=True, exist_ok=True)
        temporary = journal.with_suffix('.tmp')
        temporary.write_text(json.dumps({'id': file_id}))
        temporary.replace(journal)
        metadata = self.metadata(key, file_id)

        def new_request():
            if creating:
                return self.client.files().create(body=metadata, media_body=media, fields='id')
            return self.client.files().update(fileId=file_id, media_body=media, fields='id')

        request, failures = new_request(), 0
        while True:
            try:
                if media.resumable():
                    _, result = request.next_chunk(num_retries=0)
                    if result is None:
                        continue
                else:
                    request.execute(num_retries=0)
                if not self.verified(file_id, key, size, checksum):
                    raise RuntimeError('Drive upload checksum or size verification failed')
                return {'id': file_id}
            except Exception as error:
                status = getattr(getattr(error, 'resp', None), 'status', None)
                if not drive_transient(error) and status not in (404, 410, 409):
                    raise
                # A response can time out after Drive has committed the complete file.
                # Read errors are not evidence that the file is absent.
                if self.verified(file_id, key, size, checksum):
                    return {'id': file_id}
                if status == 409:
                    raise RuntimeError('Drive creation conflict; refusing overwrite') from error
                failures += 1
                if failures >= 5:
                    raise
                print(json.dumps({'check': 'Drive upload', 'retry': failures,
                    'error_type': type(error).__name__}), flush=True)
                time.sleep(min(2 ** failures, 16))
                if status in (404, 410):
                    # Expired resumable session: reuse the reserved ID, never a new file.
                    request = new_request()

    def save(self, key, value):
        import io
        from googleapiclient.http import MediaIoBaseUpload
        payload = json.dumps(value).encode()
        return self.put(key, MediaIoBaseUpload(io.BytesIO(payload),
            mimetype='application/json', resumable=False), len(payload))

    def upload(self, path, key):
        from googleapiclient.http import MediaFileUpload
        media = MediaFileUpload(str(path), chunksize=8 * 1024 * 1024, resumable=True)
        try:
            return self.put(key, media, path.stat().st_size)
        finally:
            media.stream().close()

    def download(self, file_id, path):
        from googleapiclient.http import MediaIoBaseDownload
        self.check_private(file_id)
        info = drive_retry(lambda: self.client.files().get(fileId=file_id,
            fields='size,md5Checksum').execute())
        temporary = path.with_name(path.name + '.download-part')
        try:
            with temporary.open('wb') as output:
                request = MediaIoBaseDownload(output, self.client.files().get_media(fileId=file_id),
                    chunksize=8 * 1024 * 1024)
                done = False
                while not done:
                    _, done = drive_retry(lambda: request.next_chunk(num_retries=0))
            digest = hashlib.md5()
            with temporary.open('rb') as downloaded:
                for chunk in iter(lambda: downloaded.read(8 * 1024 * 1024), b''):
                    digest.update(chunk)
            if (str(temporary.stat().st_size) != str(info.get('size')) or
                    digest.hexdigest() != info.get('md5Checksum')):
                raise RuntimeError('Drive download checksum or size verification failed')
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def load_music(store, root):
    # CPU music generation uses no API credits or paid provider.
    if os.getenv('MUSIC_BACKEND', 'magenta') == 'magenta':
        from music_cpu import generate
        generate(root/'music.audio')
        return ''
    # Only free sources. vidIQ-generated assets are not accepted.
    manifest = store.load('music-manifest.json', None)
    if not manifest or manifest.get('source') not in ('YouTube Audio Library', 'AI-generated (free local model)'):
        raise RuntimeError('Missing verified background music manifest in Drive')
    if manifest.get('attribution_required') and not manifest.get('attribution', '').strip():
        raise RuntimeError('Audio Library track requires attribution')
    target = root/'music.audio'
    store.download(manifest['file_id'], target)
    if hashlib.sha256(target.read_bytes()).hexdigest() != manifest['sha256']:
        raise RuntimeError('Music file differs from the licensed track in the manifest')
    duration(target)  # Reject unreadable files.
    return manifest.get('attribution', '')


def upload_video(video, thumbnail, story, state, store, key, music_credit=''):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    client = build('youtube', 'v3', credentials=Credentials.from_authorized_user_info(
        json.loads(required('YOUTUBE_TOKEN_JSON'))), cache_discovery=False)
    channels = client.channels().list(part='id', mine=True).execute()['items']
    if required('EXPECTED_CHANNEL_ID') not in [c['id'] for c in channels]:
        raise RuntimeError('OAuth account is not the expected YouTube channel')
    # Persist before insert. An interrupted/ambiguous upload requires manual reconciliation.
    # Never silently retry videos.insert and risk duplicate videos.
    state['upload_description'] = story['description'] + ('\n\n' + music_credit if music_credit.strip() else '')
    state['target_privacy'] = 'public'
    state['thumbnail_uploaded'] = False
    state['upload_metadata'] = {
        'snippet': {'categoryId': '27', 'defaultLanguage': 'en', 'defaultAudioLanguage': 'en'},
        'status': {'selfDeclaredMadeForKids': False, 'containsSyntheticMedia': True,
                   'license': 'youtube', 'embeddable': True, 'publicStatsViewable': True},
        'paidProductPlacementDetails': {'hasPaidProductPlacement': False},
    }
    state['phase'] = 'upload_started'
    store.save(key, state)
    settings = state['upload_metadata']
    body = {
        'snippet': {**settings['snippet'], 'title': story['title'],
                    'description': state['upload_description'], 'tags': story['tags']},
        'status': {**settings['status'], 'privacyStatus': state['target_privacy']},
        'paidProductPlacementDetails': settings['paidProductPlacementDetails'],
    }
    request = client.videos().insert(part='snippet,status,paidProductPlacementDetails', notifySubscribers=False,
        body=body, media_body=MediaFileUpload(str(video), chunksize=8*1024*1024, resumable=True))
    result = None
    while result is None:
        _, result = request.next_chunk(num_retries=5)
    state.update(phase='uploaded', video_id=result['id'],
                 synthetic_media_receipt=result['id'] if result.get('status', {}).get('containsSyntheticMedia', True)
                 else None)
    store.save(key, state)
    client.thumbnails().set(videoId=result['id'], media_body=MediaFileUpload(str(thumbnail))).execute()
    state['thumbnail_uploaded'] = True
    store.save(key, state)
    deadline = time.monotonic() + 1200
    while True:
        items = client.videos().list(part='status,processingDetails', id=result['id']).execute().get('items', [])
        if not items:
            raise RuntimeError('Uploaded video is not accessible for verification')
        remote = items[0]
        if remote['status']['privacyStatus'] != state['target_privacy']:
            raise RuntimeError('Public upload visibility validation failed')
        processing = remote.get('processingDetails', {}).get('processingStatus')
        upload_status = remote['status'].get('uploadStatus')
        if processing in ('failed', 'terminated') or upload_status in ('failed', 'rejected', 'deleted'):
            raise RuntimeError('YouTube rejected or failed to process the video')
        if processing == 'succeeded' and upload_status == 'processed':
            break
        if time.monotonic() >= deadline:
            raise RuntimeError('YouTube processing is still pending; upload verification is not passed')
        print(json.dumps({'check': 'YouTube processing', 'status': processing}), flush=True)
        time.sleep(20)
    state['processing_status'] = 'succeeded'
    state['phase'] = 'complete'
    store.save(key, state)


def preflight():
    needed = ['DRIVE_TOKEN_JSON']
    if not os.getenv('STORY_FILE'):
        import importlib.util
        if importlib.util.find_spec('llama_cpp') is None:
            needed.append('llama_cpp (install requirements-story.txt)')
    if os.getenv('IMAGE_BACKEND', 'cpu') == 'hf':
        needed += ['HF_TOKEN', 'IMAGE_MODEL']
    else:
        import importlib.util
        for module in ('torch', 'diffusers', 'transformers'):
            if importlib.util.find_spec(module) is None:
                needed.append(module + ' (CPU dependency)')
    import importlib.util
    if os.getenv('TTS_BACKEND', 'kokoro') == 'kokoro' and importlib.util.find_spec('kokoro') is None:
        needed.append('kokoro (CPU dependency)')
    if os.getenv('CAPTION_BACKEND', 'cpu') == 'cpu' and importlib.util.find_spec('faster_whisper') is None:
        needed.append('faster_whisper (CPU dependency)')
    if os.getenv('MUSIC_BACKEND', 'magenta') == 'magenta' and not shutil.which('node'):
        needed.append('node (CPU music dependency)')
    if os.getenv('UPLOAD_ENABLED') == 'true':
        needed += ['YOUTUBE_TOKEN_JSON', 'EXPECTED_CHANNEL_ID']
    missing = [name for name in needed if not os.getenv(name)]
    missing += [name for name in ('ffmpeg', 'ffprobe') if not shutil.which(name)]
    if missing:
        raise RuntimeError('Missing: ' + ', '.join(missing))


def run(daily=False):
    if daily and os.getenv('STORY_FILE'):
        raise RuntimeError('Daily automation cannot reuse a fixed test story')
    if daily and os.getenv('DAILY_ENABLED') != 'true':
        raise RuntimeError('Daily automation is disabled until the complete private test passes')
    preflight()
    day = dt.datetime.now(ZoneInfo('Asia/Dhaka')).date().isoformat()
    run_id = day if daily else day + '-test'
    root = Path('output') / run_id
    root.mkdir(parents=True, exist_ok=True)
    store, key = Store(), f'runs/{run_id}/state.json'
    test_record = store.load('last-private-test.json', {}) if daily else {}
    if daily and (not test_record.get('passed') or not test_record.get('remote_verification', {}).get('private_test_passed') or test_record.get('validation', {}).get('image_interval_seconds') != 10 or not test_record.get('validation', {}).get('storyboard_verified') or test_record.get('validation', {}).get('style') != 'islamic-documentary'):
        raise RuntimeError('No fully verified private HD upload test is recorded')
    state = store.load(key, {})
    if state.get('phase') in ('upload_started', 'uploaded', 'complete', 'published', 'verified_private', 'verified_public'):
        raise RuntimeError('Run already uploaded or needs upload reconciliation; inspect state before continuing')
    music_credit = load_music(store, root)
    history = store.load('history.json', [])
    story = state.get('story') or make_story(day, history)
    assert_distinct_story(story, history)
    digest = hashlib.sha256(' '.join(s['narration'] for s in story['scenes']).encode()).hexdigest()
    if digest in [h.get('hash') for h in history]:
        raise RuntimeError('Exact duplicate story rejected')
    state.update(story=story, phase='generating', hash=digest)
    store.save(key, state)
    (root/'story.json').write_text(json.dumps(story, indent=2))
    from long_video import render_complete
    report = render_complete(story, root)
    video, thumb = root/'video.mp4', root/'thumbnail.jpg'
    for name in ('video.mp4', 'thumbnail.jpg', 'captions.srt', 'story.json', 'validation.json', 'plan.json'):
        store.upload(root/name, f'runs/{run_id}/{name}')
    state['validation'] = report
    if (root/'music.notes.json').exists():
        state['music_arrangement'] = json.loads((root/'music.notes.json').read_text())
    state['phase'] = 'rendered'
    store.save(key, state)
    if os.getenv('UPLOAD_ENABLED') == 'true':
        upload_video(video, thumb, story, state, store, key, music_credit)
    if state['phase'] == 'complete':
        history.append({'title': story['title'], 'hash': digest, 'run': run_id,
            'format': story.get('format'), 'topic_id': story.get('topic_id'),
            'plot': ' '.join(scene.get('summary', '') for scene in story['scenes'])})
        store.save('history.json', history)
        if not daily:
            store.save('last-private-test.json', {'passed': True, 'run': run_id, 'video_id': state['video_id'], 'validation': state['validation']})
    print(json.dumps({'run': run_id, 'phase': state['phase'], 'video_id': state.get('video_id')}))


if __name__ == '__main__':
    os.environ.setdefault('CONTENT_TYPE', 'islamic-documentary')
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['preflight', 'test', 'daily'])
    command = parser.parse_args().command
    if command == 'preflight':
        preflight()
    else:
        run(daily=command == 'daily')

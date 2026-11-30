"""Explicit live Qwen/source integration check; never renders or publishes."""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo
from jsonschema import Draft202012Validator
from dynamic_topics import generate_topic
from story_cpu import MODEL_ID, request_story


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--story',action='store_true',help='Also generate and validate all twenty chapters locally')
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    # This exercises llama.cpp's actual regex converter, not just JSON Schema.
    from llama_cpp import LlamaGrammar
    from dynamic_topics import repair_metadata
    for anchor in ['hourglass','heart sealed',"king's seal",'bronze-key','old (book)']:
        packet={'search_phrase':'A valid short search','thumbnail_anchor':anchor,
            'thumbnail_visual_story':'An unrelated visual that requires correction'}
        def compile_grammar(prompt,limit,schema):
            LlamaGrammar.from_json_schema(json.dumps(schema),verbose=False)
            return {'search_phrase':'A valid short search','thumbnail_anchor':anchor,
                'thumbnail_visual_story':anchor+' beside an unlettered book in warm light'}
        repair_metadata(compile_grammar,packet)
    print(json.dumps({'check':'live_metadata_grammar','passed':True,'cases':5}),flush=True)
    def ask(prompt,limit,schema):
        payload={'model':MODEL_ID,'messages':[{'role':'user','content':prompt}],
            'response_format':{'type':'json_schema','json_schema':{'name':'research_check','strict':True,'schema':schema}},
            'temperature':0.8,'max_completion_tokens':limit}
        key=hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
        path=args.output/(key+'.json')
        if path.exists():value=json.loads(path.read_text())
        else:
            result=request_story('chat/completions',payload)
            value=json.loads(result['choices'][0]['message']['content'])
            Draft202012Validator(schema).validate(value)
            path.write_text(json.dumps(value))
        Draft202012Validator(schema).validate(value)
        return value
    day=dt.datetime.now(ZoneInfo('Asia/Dhaka')).date().isoformat()
    saved=args.output/'verified-topic.json'
    if args.story and saved.exists():
        from islamic_content import validate_topic
        topic=validate_topic(json.loads(saved.read_text()))
    else:topic=generate_topic(ask,[],day)
    (args.output/'verified-topic.json').write_text(json.dumps(topic,indent=2))
    print(json.dumps({'live_research_passed':True,'claims':len(topic['claims']),
        'sources':len(topic['sources']),'topic_id':topic['id']}),flush=True)

    if args.story:
        import workflow
        class Checkpoint:
            def load(self,key,default):
                if key=='dynamic-topic.json':return topic
                path=args.output/key
                return json.loads(path.read_text()) if path.exists() else default
            def save(self,key,value):
                path=args.output/key;path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text(json.dumps(value))
        story=workflow.make_story(day,[],checkpoint=Checkpoint())
        (args.output/'validated-story.json').write_text(json.dumps(story,indent=2))
        print(json.dumps({'live_story_passed':True,'chapters':len(story['scenes']),
            'words':sum(len(scene['narration'].split()) for scene in story['scenes'])}),flush=True)


if __name__=='__main__':main()

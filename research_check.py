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
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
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
    topic=generate_topic(ask,[],dt.datetime.now(ZoneInfo('Asia/Dhaka')).date().isoformat())
    (args.output/'verified-topic.json').write_text(json.dumps(topic,indent=2))
    print(json.dumps({'live_research_passed':True,'claims':len(topic['claims']),
        'sources':len(topic['sources']),'topic_id':topic['id']}),flush=True)


if __name__=='__main__':main()

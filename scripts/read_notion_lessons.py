"""Read day pages containing structured HSK5 lessons from a private Notion inbox."""
import datetime as dt
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID

from import_materials import JAPAN, SOURCE_ID, batch_id, parse_notion_sources


def notion_children(page_id, token):
    endpoint = f'https://api.notion.com/v1/blocks/{UUID(page_id)}/children'
    query = {'page_size': 100}
    while True:
        request = Request(endpoint + '?' + urlencode(query), headers={
            'Authorization': 'Bearer ' + token,
            'Notion-Version': '2026-12-01',
        })
        for attempt in range(3):
            try:
                with urlopen(request, timeout=20) as response:
                    result = json.load(response)
                break
            except HTTPError as error:
                if error.code not in (429, 500, 502, 503, 504, 529) or attempt == 2:
                    raise RuntimeError(f'Notion API returned HTTP {error.code}') from None
                time.sleep(2 ** (attempt + 1))
            except (URLError, TimeoutError):
                if attempt == 2:
                    raise RuntimeError('Notion API connection failed') from None
                time.sleep(2 ** (attempt + 1))
        yield from result['results']
        if not result['has_more']:
            return
        query['start_cursor'] = result['next_cursor']


def read_day(blocks, date):
    chunks = [''.join(fragment['plain_text'] for fragment in block['code']['rich_text'])
              for block in blocks if block.get('type') == 'code' and block['code']['language'] == 'json']
    try:
        lesson = json.loads('\n'.join(chunks))
    except json.JSONDecodeError:
        raise ValueError(f'Notion lesson {date} has missing or invalid JSON') from None
    if not isinstance(lesson, dict) or lesson.get('date') != date:
        raise ValueError(f'Notion lesson date must match its page title: {date}')
    return lesson


def collect_lessons(children, root_id, existing, today):
    imported = {batch_id(batch) for batch in existing['batches']}
    pending = {}
    for block in children(root_id):
        if block.get('type') != 'child_page':
            continue
        title = block['child_page']['title']
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', title):
            continue
        date = dt.date.fromisoformat(title)
        if date > today or f'daily-chatgpt-{SOURCE_ID}-{date}' in imported:
            continue
        if title in pending:
            raise ValueError(f'Multiple unpublished Notion pages have the date {title}')
        pending[title] = block['id']
    return [read_day(children(page_id), date) for date, page_id in sorted(pending.items())]


def main():
    settings = json.loads(os.environ['HSK5_NOTION_SOURCE'])
    token = settings['token']
    if not isinstance(token, str) or not token.strip():
        raise ValueError('HSK5_NOTION_SOURCE requires a Notion read token')
    today = dt.datetime.now(JAPAN).date()
    existing = json.loads(Path('daily-materials.json').read_text(encoding='utf-8'))
    lessons = collect_lessons(lambda page_id: notion_children(page_id, token),
                              settings['page_id'], existing, today)
    batches = parse_notion_sources(lessons, today)
    public_lessons = [{'date': b['date'], 'title': b['title'].removeprefix('ChatGPT · '),
                       'sentences': b['sentences'], 'vocabulary': b['vocabulary']} for b in batches]
    output = Path('_cloud-import')
    output.mkdir(exist_ok=True)
    (output / 'source-lessons.json').write_text(json.dumps(public_lessons, ensure_ascii=False), encoding='utf-8')
    print(f'Notion inbox is reachable. Found {len(lessons)} unpublished lesson(s).')


if __name__ == '__main__':
    try:
        main()
    except (KeyError, TypeError, ValueError, RuntimeError) as error:
        # Errors from configuration JSON can contain the token. Log only supported
        # operational errors and our dated validation messages.
        if isinstance(error, json.JSONDecodeError):
            sys.exit('HSK5_NOTION_SOURCE must be valid JSON')
        if isinstance(error, (KeyError, TypeError)):
            sys.exit('Notion source configuration or lesson JSON is missing a required field')
        sys.exit(str(error))

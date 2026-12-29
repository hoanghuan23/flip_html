"""Research has public web access through bounded host tools; other tasks do not."""
import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from backend.codex_task_session import TaskVideoSession
from backend.research_tools import PAGE_SIZE, ResearchBrowser, public_url


FAKE_RESEARCH_SERVER = r'''
import json, sys
def send(**data): print(json.dumps(data), flush=True)
for line in sys.stdin:
    req=json.loads(line)
    method=req.get('method')
    if method=='initialize': send(id=req['id'],result={})
    elif method=='initialized': pass
    elif method=='thread/start':
        p=req['params']
        assert p['isolatedDynamicTools'] and p['environments']==[]
        assert {t['name'] for t in p['dynamicTools']}=={'task_complete','research_search','research_read'}
        send(id=req['id'],result={'thread':{'id':'research'}})
    elif method=='turn/start':
        send(id=req['id'],result={'turn':{'id':'turn'}})
        send(id='read',method='item/tool/call',params={'threadId':'research','turnId':'turn',
             'tool':'research_read','arguments':{'url':'https://example.org/report'}})
        reply=json.loads(sys.stdin.readline())
        assert reply['result']['success']
        data=json.loads(reply['result']['contentItems'][0]['text'])
        assert '2030' in data['text']
        result={'sufficient':True,'reason':'','summary':'Tuyến A tới B năm 2030.',
                'status':'sources_reported','sources':[{'title':'Report','url':'https://example.org/report',
                'claims':['Đến năm 2030, tuyến nối A tới B.']}]}
        send(id='done',method='item/tool/call',params={'threadId':'research','turnId':'turn',
             'tool':'task_complete','arguments':{'text':json.dumps(result)}})
        reply=json.loads(sys.stdin.readline())
        assert reply['result']['success']
        send(method='thread/tokenUsage/updated',params={'threadId':'research','turnId':'turn',
             'tokenUsage':{'total':{'inputTokens':100,'outputTokens':20,'cachedInputTokens':0}}})
        send(method='turn/completed',params={'threadId':'research','turn':{'status':'completed'}})
    else: raise AssertionError(method)
'''


class ResearchToolsTests(unittest.TestCase):
    def test_isolated_research_turn_reads_a_source_and_returns_verified_evidence(self):
        from backend import codex_cli
        from plant_kurzge import request_text
        from token_usage import usage_task
        actual = subprocess.Popen

        def start(command, **kwargs):
            if command[0] == 'fake-codex':
                return actual([sys.executable, '-u', '-c', FAKE_RESEARCH_SERVER], **kwargs)
            return actual(command, **kwargs)

        with (patch.dict(os.environ, {'VIDEO_AI_BACKEND': 'codex-cli', 'CODEX_CLI_TIMEOUT_SECONDS': '10'}),
              patch.object(codex_cli, 'executable', return_value='fake-codex'),
              patch.object(codex_cli, 'check_login'), patch.object(codex_cli.subprocess, 'Popen', side_effect=start),
              patch('backend.research_tools.fetch_public', return_value=(
                  'https://example.org/report', 'text/plain', 'Đến năm 2030, tuyến nối A tới B.'))):
            with codex_cli.video_session({'content': 'Research fixture'}) as workspace:
                with patch.dict(os.environ, {codex_cli.WORKSPACE_ENV: str(workspace)}), usage_task('research'):
                    result = json.loads(request_text('Đọc báo cáo về tuyến theo giai đoạn.'))
                self.assertIn('2030', result['sources'][0]['retrieved_text'])
                evidence, = (workspace / 'tasks').glob('*/research_evidence.json')
                self.assertIn('https://example.org/report', json.loads(evidence.read_text()))

    def test_search_results_require_reading_before_they_can_be_cited(self):
        rss = '<rss><channel><item><title>Report</title><link>https://example.org/report</link><description>Preview</description></item></channel></rss>'
        browser = ResearchBrowser()
        with patch('backend.research_tools.fetch_public', return_value=('https://www.bing.com', 'text/xml', rss)):
            result = browser.call('research_search', {'query': 'report routes'})
        self.assertEqual(result['results'][0]['url'], 'https://example.org/report')
        reply = {'sufficient': True, 'status': 'sources_reported', 'summary': 'Report',
                 'sources': [{'title': 'Report', 'url': 'https://example.org/report', 'claims': ['A → B']} ]}
        with self.assertRaisesRegex(ValueError, 'research_read'):
            browser.finish(json.dumps(reply))
        with patch('backend.research_tools.fetch_public', return_value=(
                'https://example.org/report', 'text/html', '<title>Report</title><article>A → B</article><script>bad()</script>')):
            page = browser.call('research_read', {'url': 'https://example.org/report'})
        self.assertNotIn('bad()', page['text'])
        saved = json.loads(browser.finish(json.dumps(reply)))
        self.assertIn('A → B', saved['sources'][0]['retrieved_text'])

    def test_redirect_aliases_pagination_cache_and_budget(self):
        browser = ResearchBrowser()
        with patch('backend.research_tools.fetch_public', return_value=(
                'https://example.org/final', 'text/plain', 'A' * (PAGE_SIZE + 100))) as fetch:
            first = browser.call('research_read', {'url': 'https://example.org/original'})
            second = browser.call('research_read', {'url': 'https://example.org/original', 'offset': first['next_offset']})
        fetch.assert_called_once()
        self.assertEqual(first['next_offset'], PAGE_SIZE)
        self.assertIsNone(second['next_offset'])
        self.assertEqual(len(second['text']), 100)
        browser.calls = 24
        with self.assertRaisesRegex(ValueError, 'ngân sách'):
            browser.call('research_search', {'query': 'anything'})

    def test_urls_reject_credentials_private_networks_and_redirect_targets(self):
        for url in ('file:///etc/passwd', 'https://u:p@example.org/', 'http://example.org:8080/'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                public_url(url)
        for address in ('127.0.0.1', '10.0.0.1', '169.254.169.254', '::1'):
            with self.subTest(address=address), patch('socket.getaddrinfo', return_value=[
                    (socket.AF_INET, socket.SOCK_STREAM, 6, '', (address, 80))]):
                with self.assertRaisesRegex(ValueError, 'nội bộ'):
                    public_url('http://example.org/')

    def test_only_research_threads_receive_web_tools_and_never_inherit_other_tools(self):
        with tempfile.TemporaryDirectory() as folder:
            session = TaskVideoSession({}, metrics=None)
            session.root = Path(folder)
            session.call = Mock(return_value={'thread': {'id': 'research-thread'}})
            session.open_thread(session.root, {'kind': 'text', 'metadata': {'work_kind': 'research'}})
            params = session.call.call_args.args[1]
            self.assertTrue(params['isolatedDynamicTools'])
            self.assertEqual(params['environments'], [])
            self.assertEqual({tool['name'] for tool in params['dynamicTools']},
                             {'task_complete', 'research_search', 'research_read'})
            session.open_thread(session.root, {'kind': 'text', 'metadata': {'work_kind': 'animation'}})
            params = session.call.call_args.args[1]
            self.assertEqual([tool['name'] for tool in params['dynamicTools']], ['task_complete'])
            self.assertIn('No shell, network', params['developerInstructions'])

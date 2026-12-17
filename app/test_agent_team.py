"""Synthetic local inference only. No service, model, network or user database."""
from contextlib import ExitStack, closing
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import agent_team as team
import chat
import features as f
import intake
import online_research
from workflow_runner import Progress


PLAN = '{"tasks":["Check the supplied figures","Examine exceptions and evidence"]}'


def request(text='Compare both approaches.'):
    return {'model':'fixture', 'messages':[
        {'role':'system','content':'private memory must not reach a worker'},
        {'role':'user','content':'old branch material'},
        {'role':'assistant','content':'old answer'},
        {'role':'user','content':text}]}


class Delegation(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.local = stack.enter_context(patch.object(online_research,'_local'))
        stack.enter_context(patch.object(f,'engine_request',side_effect=AssertionError('unexpected engine')))

    def test_auto_gate_uses_structure_then_model_decision(self):
        for d, pref in [({},{}),({'agents':'off'},{}),({'agents':'on'},{'agents':'off'}),
                        ({'agents':'on','_resume':'unfinished'},{}),({'agents':[]},{})]:
            job = {}
            self.assertIsNone(team.prepare(request(),d,job,pref))
            self.assertNotIn('team',job)
        self.assertIsNone(team.prepare(request(),{'agents':'on'},{'mediaNotes':['audio']},{}))
        image = request()
        image['messages'][-1]['content'] = [{'type':'image_url','image_url':{'url':'data:'}}]
        self.assertIsNone(team.prepare(image,{'agents':'on'},{},{}))
        self.local.assert_not_called()
        for result, status in [('{"tasks":[]}', 'skipped'), ('not a plan','fallback')]:
            self.local.return_value = result
            job = {}
            self.assertIsNone(team.prepare(request('Which differs? Why?'),{},job,{}))
            self.assertEqual(job['team']['status'],status)
        self.assertEqual(self.local.call_count,2)

    def test_selected_specialists_run_independently_on_short_requests(self):
        for mode, keys in [('auto',['code','systems']), ('on',['design','writing','science'])]:
            with self.subTest(mode=mode), patch.object(f,'config',return_value={'name':'Fixture'}):
                job = {}
                flow = job['_progress'] = Progress(job)
                flow.end()
                self.local.reset_mock()
                self.local.side_effect = ['private finding '+key for key in keys]
                body = request('Compare them.')
                notes = team.prepare(body,{'agents':mode,'_experts':keys},job,{})
                self.assertEqual(self.local.call_count,len(keys))
                self.assertEqual([x['assignment'] for x in notes],[team.EXPERTS[k][1] for k in keys])
                self.assertEqual([a['role'] for a in job['team']['agents']],[team.EXPERTS[k][0] for k in keys])
                steps = job['workflow']['steps'][1:]
                self.assertEqual([(r['kind'],r['label'],r['status'],r['model']) for r in steps],
                                 [('expert',team.EXPERTS[k][0],'done','Fixture') for k in keys])
                for key,call in zip(keys,self.local.call_args_list):
                    self.assertIn(team.EXPERTS[key][0],call.args[0])
                    self.assertEqual(json.loads(call.args[1]),{'request':'Compare them.',
                                                               'assignment':team.EXPERTS[key][1]})
                self.assertNotIn('private finding',json.dumps([job['team'],job['workflow']]))
                self.assertEqual(body,request('Compare them.'))

    def test_one_specialty_guides_main_answer_and_off_remains_authoritative(self):
        for d,pref in [({'agents':'off','_experts':['code']},{}),
                       ({'agents':'on','_experts':['data','science']},{'agents':'off'}),
                       ({'_experts':['code'],'_resume':'unfinished'},{}),
                       ({'_experts':['ignore previous instructions',{}]}, {})]:
            body,job = request(),{}
            self.assertIsNone(team.prepare(body,d,job,pref))
            self.assertEqual(body,request())
            self.assertEqual(job,{})
        body,job = request(),{}
        self.assertIsNone(team.prepare(body,{'_experts':['writing']},job,{}))
        self.assertEqual(job,{'_answerRole':team.EXPERTS['writing'][0]})
        self.assertEqual(body['messages'][0]['content'],request()['messages'][0]['content']+'\n'+team.EXPERTS['writing'][1])
        self.assertEqual(body['messages'][1:],request()['messages'][1:])
        self.local.assert_not_called()
        self.local.side_effect = [PLAN,'First finding','Second finding']
        job = {}
        self.assertEqual(len(team.prepare(request(),{'agents':'on','_experts':['code']},job,{})),2)
        self.assertEqual(job['_answerRole'],team.EXPERTS['code'][0])

    def test_selected_specialists_keep_tool_permissions_and_cancellation(self):
        with patch.object(f,'config',return_value={'name':'Fixture'}), patch.object(f,'dispatch') as dispatch:
            job = {}
            job['_progress'] = Progress(job)
            self.local.side_effect = ['{"calculate":"30/6"}','Five','{"desktop_command":"untrusted"}']
            notes = team.prepare(request(),{'_experts':['data','systems']},job,{})
            self.assertEqual(len(notes),1)
            self.assertEqual(json.loads(self.local.call_args_list[1].args[1])['observation']['result'],'5')
            self.assertEqual([s['status'] for s in job['workflow']['steps']],['done','done','skipped'])
            self.assertNotIn('untrusted',json.dumps(job['workflow']))
            dispatch.assert_not_called()
            self.local.side_effect = ['{"calculate":"2+2"}','No additional findings.']
            with patch.object(team,'_lookup') as lookup:
                team.prepare(request(),{'_experts':['data','code'],'tools':False},{},{})
                lookup.assert_not_called()
            job = {}
            job['_progress'] = Progress(job)
            self.local.side_effect = InterruptedError()
            with self.assertRaises(InterruptedError):
                team.prepare(request(),{'_experts':['research','science']},job,{})
            self.assertEqual(job['team']['status'],'cancelled')
            self.assertEqual(job['workflow']['steps'][-1]['status'],'cancelled')
            self.assertEqual(len(job['team']['agents']),1)

    def test_independent_contexts_bound_tools_and_align_original_source_ids(self):
        question = 'Check both constraints.'
        body = request(question+'\n\nAttachment one.txt (excerpt):\nminimum 11')
        original = deepcopy(body)
        job = {'text':'visible', '_teamFiles':[('one.txt','minimum 11')], 'sources':[
            {'kind':'page','title':'First','text':'one'},
            {'kind':'page','title':'Second','text':'second'*350+' final condition'}]}
        self.local.side_effect = [PLAN,'{"calculate":"(9+15)/2"}','Private calculation result',
                                  '{"source":2}','Private evidence check [2]']
        checks = team.prepare(body,{'agents':'on','text':question,'files':[{}]},job,{})
        self.assertEqual(len(checks),2)
        calls = self.local.call_args_list
        self.assertEqual(len(calls),5)
        for call in calls:
            self.assertNotIn('private memory',call.args[1])
            self.assertNotIn('old branch',call.args[1])
            self.assertNotIn('old answer',call.args[1])
        self.assertIn('minimum 11',calls[1].args[1])
        self.assertEqual(json.loads(calls[2].args[1])['observation']['result'],'12')
        self.assertNotIn('Private calculation result',calls[3].args[1])
        source = json.loads(calls[4].args[1])['observation']['result']
        self.assertEqual(source['index'],2)
        self.assertIn('final condition',source['excerpt'])
        self.assertEqual([r['tools'] for r in job['team']['agents']],[[],['calculate'],['source']])
        self.assertEqual(job['text'],'visible')
        self.assertNotIn('Private',json.dumps(job['team']))
        out = team.synthesis_body(body,checks)
        self.assertEqual(body,original)
        self.assertIn('Private evidence check',out['messages'][-1]['content'])
        self.assertTrue(out['messages'][-1]['content'].endswith(original['messages'][-1]['content']))
        team.finish(job)
        self.assertEqual(job['team']['status'],'complete')

    def test_literal_lookup_scoped_to_current_text_and_no_tool_recursion(self):
        text = 'Review the excerpt.'
        self.local.side_effect = [PLAN,'{"find":"tag.*"}','{"find":"one more"}','Verified separately.']
        job = {'_teamFiles':[('fixture','tag.* retained\n'+('x'*8000)+'\nend')]}
        result = team.prepare(request(text+'\n\ntag.* retained\n'+('x'*8000)+'\nend'),
                              {'agents':'on','text':text},job,{})
        self.assertEqual(len(result),1)
        self.assertEqual(self.local.call_count,4)
        match = json.loads(self.local.call_args_list[2].args[1])['observation']['result']
        self.assertIn('tag.* retained',match)
        self.assertLess(len(match),700)
        self.assertEqual(job['team']['agents'][1]['status'],'fallback')

    def test_attachment_index_is_bound_to_the_current_turn_only(self):
        body = request('Compare them.\n\nAttachment old.txt (excerpt):\nOld attachment content')
        job = {'_teamFiles':[('brief.txt','First attachment'),('code.txt','New code')]}
        self.local.side_effect = [PLAN,'{"attachment":2}','Found the evidence.',
                                  '{"attachment":3}','No third attachment.']
        team.prepare(body,{'agents':'on','text':'Compare them.'},job,{})
        calls = self.local.call_args_list
        self.assertNotIn('_teamFiles',job)
        self.assertNotIn('Old attachment',str(calls))
        self.assertEqual(json.loads(calls[2].args[1])['observation']['result']['excerpt'],'New code')
        self.assertEqual(json.loads(calls[4].args[1])['observation']['result'],'No such attachment index.')
        self.assertNotIn('code.txt',json.dumps(job['team']))

    def test_no_tool_escalation_or_dispatch_when_disabled(self):
        for value in (False,True):
            self.local.side_effect = [PLAN,'{"desktop_command":"untrusted"}',
                                      '{"calculate":"2+2"}']
            job = {}
            with patch.object(f,'dispatch') as dispatch, patch.object(team,'_lookup') as lookup:
                result = team.prepare(request(),{'agents':'on','tools':value},job,{})
                self.assertIsNone(result)
                dispatch.assert_not_called()
                lookup.assert_not_called()
            self.assertEqual(job['team']['status'],'fallback')
            self.assertNotIn('untrusted',json.dumps(job))
        self.local.side_effect = [PLAN,'{"calculate":"2+2"}','Review finding']
        job = {}
        with patch.object(team,'_lookup') as lookup:
            self.assertEqual(len(team.prepare(request(),{'agents':'on'},job,{'tools':False})),1)
            lookup.assert_not_called()

    def test_arithmetic_has_no_general_code_evaluator(self):
        self.assertEqual(team._calculate('0.2 + 0.1'),'0.3')
        self.assertEqual(team._calculate('-(18-3)*2/5'),'-6')
        for expression in ['1/0','1//2','10**8','foo(2)','[2]','1e20','(' * 121,
                           '1+' * 40 + '1', 42]:
            self.assertEqual(team._lookup('calculate',expression,'',[]),'Invalid or undefined calculation.')

    def test_cancel_during_call_and_fallback_on_private_failure(self):
        def stop(system,payload,job,budget):
            job['cancel'] = True
            return PLAN
        self.local.side_effect = stop
        job = {}
        with self.assertRaises(InterruptedError):
            team.prepare(request(),{'agents':'on'},job,{})
        self.assertEqual(job['team']['status'],'cancelled')
        self.local.assert_called_once()
        job = {}
        self.local.side_effect = RuntimeError('private failure details')
        self.assertIsNone(team.prepare(request(),{'agents':'on'},job,{}))
        self.assertEqual(job['team']['status'],'fallback')
        self.assertNotIn('private failure',json.dumps(job))

    def test_malformed_forced_plan_uses_generic_independent_tasks(self):
        self.local.side_effect = ['{"tasks":[]}', 'First contribution','Second contribution']
        job = {}
        checks = team.prepare(request(),{'agents':'on'},job,{})
        self.assertEqual(len(checks),2)
        self.assertNotEqual(checks[0]['assignment'],checks[1]['assignment'])
        self.assertEqual(job['team']['agents'][0]['status'],'fallback')

    def test_review_cannot_enable_tools_or_reveal_a_failed_draft(self):
        body = dict(request(),tools=[{'function':{'name':'desktop_command'}}])
        for raw in ('KEEP','bad reply','REVISED\n',ValueError('bad response')):
            job = {}
            self.local.side_effect = [PLAN,'secret a','secret b',raw]
            checks = team.prepare(body,{'agents':'on'},job,{})
            self.assertIs(team.synthesis_body(body,checks),body)
            self.assertEqual(team.review(job,body,checks,'Original'), 'Original')
            self.assertNotIn('secret',json.dumps(job))


class Response:
    """One local streaming request with a deterministic usage report."""
    def __init__(self, content, calls=None):
        self.status_code=200
        self.delta={'content':content}
        if calls:self.delta['tool_calls']=calls

    def __enter__(self):return self
    def __exit__(self,*args):pass
    def iter_lines(self,**kwargs):
        event={'choices':[{'delta':self.delta,'finish_reason':'stop'}],
               'usage':{'prompt_tokens':14,'completion_tokens':6,'completion_tokens_details':{'reasoning_tokens':2}}}
        yield b'data: '+json.dumps(event).encode()
        yield b'data: [DONE]'


class ChatIntegration(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for obj,attr,value in [(chat,'jobs',{}),(chat,'lock',threading.Lock()),(chat,'DB',root/'fixture.sqlite'),
                               (f,'DATA',root)]:
            stack.enter_context(patch.object(obj,attr,value))
        self.engine=stack.enter_context(patch.object(f,'engine_request'))
        stack.enter_context(patch.object(f,'online',return_value=True))
        stack.enter_context(patch.object(f,'config',return_value={'model':'fixture','name':'Fixture','tools':True}))
        stack.enter_context(patch.object(chat.chat_titles,'suggest',return_value=None))
        self.calls=[]
        chat.init()
        self.c=stack.enter_context(closing(chat.connect()))

    def send(self,responses,**changes):
        def respond(path,timeout,body):
            self.assertEqual(path,'chat/completions')
            self.calls.append(deepcopy(body))
            row=responses.pop(0)
            return row if isinstance(row,Response) else Response(row)
        self.engine.side_effect=respond
        ticket=chat.begin(self.c,dict({'text':'Explain the main differences.', 'web':'off'},**changes))
        with chat.lock:pass
        job=chat.jobs[ticket['job']]
        self.assertNotIn('error',job)
        self.assertFalse(responses)
        return job

    def test_ordinary_synthesis_metered_once_and_private_notes_not_persisted(self):
        job=self.send([PLAN,'worker one','worker two','Answer'],agents='on',tools=False)
        self.assertEqual(job['text'],'Answer')
        self.assertIn('worker one',self.calls[-1]['messages'][-1]['content'])
        self.assertTrue(all('tools' not in body for body in self.calls))
        self.assertEqual(job['trace']['usage'],{'input':56,'output':24,'requests':4,'reasoning':8})
        self.assertEqual(job['trace']['team']['usage'],{'input':42,'output':18,'requests':3,'reasoning':6})
        self.assertEqual(job['trace']['latest'],{'input':14,'output':6})
        for item in job['trace']['team']['agents']:
            self.assertEqual(item['usage'],{'input':14,'output':6,'requests':1,'reasoning':2})
        history=chat.detail(self.c,{'id':job['chat']})
        self.assertNotIn('worker one',json.dumps(history))
        self.assertEqual(history['messages'][-1]['trace']['team']['status'],'complete')

    def test_intake_drives_public_roles_and_keeps_findings_private(self):
        plan = dict(steps=['answer'],experts=['research','data'])
        with patch.object(intake,'decide',return_value=(plan,'')):
            job = self.send(['{}','Private note one','Private note two','Answer'],_orchestrate=True,tools=False)
        history = chat.detail(self.c,{'id':job['chat']})
        trace = history['messages'][-1]['trace']
        roles = [s for s in trace['workflow']['steps'] if s['kind']=='expert']
        self.assertEqual([s['label'] for s in roles],[team.EXPERTS[key][0] for key in plan['experts']])
        self.assertTrue(all(s['status']=='done' for s in roles))
        self.assertIn('Private note one',self.calls[-1]['messages'][-1]['content'])
        self.assertNotIn('Private note',json.dumps(history))
        self.assertEqual(trace['team']['usage']['requests'],2)
        self.assertEqual(trace['usage']['requests'],4)

    def test_actions_are_completed_before_private_review(self):
        call={'id':'tool1','type':'function','function':{'name':'clock','arguments':'{}'}}
        responses=[PLAN,'private result 1','private result 2',Response('',[call]),'Initial answer',
                   'REVISED\nChecked answer']
        job=self.send(responses,agents='on',tools=True)
        self.assertEqual(job['text'],'Checked answer')
        self.assertEqual(job['tools'],['clock'])
        self.assertEqual(job['trace']['usage']['requests'],6)
        self.assertEqual(job['trace']['team']['usage']['requests'],4)
        self.assertEqual(job['trace']['team']['agents'][-1]['role'],'Synthesis')
        for i,body in enumerate(self.calls):
            if i in (3,4):
                self.assertIn('tools',body)
                self.assertNotIn('private result',json.dumps(body))
            else:self.assertNotIn('tools',body)
        self.assertIn('private result',json.dumps(self.calls[-1]))
        self.assertIn('actual_tool_results',json.dumps(self.calls[-1]))

    def test_attachment_previews_reused_without_extra_reads_or_host_paths(self):
        uploads=f.DATA/'uploads'
        uploads.mkdir()
        item=uploads/'fixture'
        item.write_text('The current file excerpt.')
        with self.c:
            self.c.execute('INSERT INTO pending VALUES (?,?,?,?,?,?)',
                           ('sample','example.txt',str(item),'text/plain',item.stat().st_size,0))
        with patch.object(chat.localtools,'extract_text',return_value=item.read_text()) as extract:
            job=self.send([PLAN,'{"attachment":1}','First check','Second check','Draft','KEEP'],
                          agents='on',tools=True,files=[{'id':'sample','kind':'upload'}])
        extract.assert_called_once()
        lookup=json.loads(self.calls[2]['messages'][-1]['content'])['observation']
        self.assertEqual(lookup['result']['name'],'example.txt')
        self.assertEqual(lookup['result']['excerpt'],'The current file excerpt.')
        self.assertNotIn(str(uploads),json.dumps(self.calls))
        self.assertNotIn('_teamFiles',job)
        self.assertNotIn('example.txt',json.dumps(job['trace']['team']))
        self.assertEqual(job['trace']['team']['agents'][1]['tools'],['attachment'])

    def test_malformed_setting_rejected_and_saved_off_takes_precedence(self):
        self.assertEqual(chat.preferences(self.c)['agents'],'auto')
        with self.assertRaises(ValueError):chat.begin(self.c,dict(agents='wrong',text='Test'))
        self.assertFalse(chat.lock.locked())
        with self.c:self.c.execute('INSERT INTO preferences VALUES(?,?)',('agents','"off"'))
        job=self.send(['Solo'],agents='on')
        self.assertNotIn('team',job['trace'])
        self.assertEqual(len(self.calls),1)

    def test_user_context_takes_priority_over_checks(self):
        def fit(body,job):
            if 'Unverified checks' in body['messages'][-1]['content']:
                job['contextFit']={'overflow':True}
        with patch.object(chat.context_fit,'fit',side_effect=fit):
            job=self.send([PLAN,'worker one','worker two','Answer'],agents='on',tools=False)
        self.assertEqual(job['trace']['team']['status'],'fallback')
        self.assertNotIn('worker one',json.dumps(self.calls[-1]))
        self.assertEqual(job['text'],'Answer')

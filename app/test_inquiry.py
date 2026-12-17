"""Offline behavior checks for evidence-driven planning across unrelated tasks."""
import json
import unittest
from unittest.mock import patch
import evidence
import inquiry
import online_research
import research_reader

ONE=dict(url='https://example.org/a',kind='page',title='Cycle lanes',text='Measurements of cycle lanes.')
TWO=dict(url='https://example.edu/b',kind='page',title='Lanes analysis',text='Independent data for cycling and cycle lanes.')
PLAN=dict(action='search',queries=['cycle lanes','cycle lanes measurement'],complex=True)

class InquiryTests(unittest.TestCase):
    def run_plan(self,plan,responses=(),sources=(),question='Compare cycle lanes.',job=None):
        output={} if job is None else job
        with patch('page_evidence.enrich',side_effect=lambda rows,*args,**kwargs:rows), patch.object(online_research,'_local',side_effect=[json.dumps(p) for p in (plan,*responses)]) as model, \
             patch.object(research_reader,'collect_round',side_effect=sources) as read:
            inquiry.investigate(question,'general',output)
            self.calls=model.call_args_list
            self.fetches=read.call_args_list
        return output

    def test_second_pass_uses_gaps_and_keeps_citations_stable(self):
        job=self.run_plan(PLAN,[dict(keep=[1],complete=False,queries=['cycle lanes research']),
            dict(keep=[2,1],complete=True)],[[ONE],[TWO]])
        self.assertEqual(job['sources'],[TWO,ONE])
        self.assertEqual(self.fetches[-1].args[0],['cycle lanes research'])
        self.assertEqual(job['web']['rounds'],2)
        self.assertEqual(job['web']['pagesRead'],2)
        self.assertEqual(job['web']['sites'],2)
        self.assertIn('cycle lanes measurement', self.calls[1].args[1])
        self.assertIn('Independent data',self.calls[2].args[1])

    def test_simple_task_can_stop_with_support(self):
        output=self.run_plan(dict(PLAN,complex=False),[dict(keep=[1,2],complete=True)],[[ONE,TWO]])
        self.assertEqual(len(self.fetches),1)
        self.assertEqual(output['web']['rounds'],1)

    def test_bad_evidence_does_not_become_a_source(self):
        plan=dict(PLAN,complex=False)
        job=self.run_plan(plan,[dict(keep=[],complete=False,queries=['cycle lanes data']),
                dict(queries=['cycle lanes guide'])],[[ONE],[],[]])
        self.assertNotIn('sources',job)
        self.assertEqual(job['web']['status'],'unsupported')

    def test_offline_intent_and_secrets(self):
        for q in ['My password is sample', 'Keep this local only', 'Look up 192.168.1.1','Do not use the internet. Explain this.','Check my files']:
            with self.subTest(q):
                job=self.run_plan({},question=q)
                self.assertFalse(self.calls)
                self.assertFalse(self.fetches)
                self.assertEqual(job['web']['status'],'local')

    def test_no_forced_browsing_for_local_tasks(self):
        job=self.run_plan(dict(action='local'),question='Multiply seven by nine.')
        self.assertFalse(self.fetches)
        self.assertEqual(job['web']['status'],'local')

    def test_clarify_without_guessing(self):
        plan=dict(action='clarify',ask='Which area are you interested in?')
        job=self.run_plan(plan)
        self.assertEqual(job['_ask'],plan['ask'])
        self.assertTrue(job['web']['pending'])
        self.assertFalse(self.fetches)

    def test_public_query_constraints(self):
        rejected=['cycle https://evil.example.org','alice@example.org cycle','10.52.0.4 cycle','cycle my password','irrelevant data','cycle /tmp/secret','cycle\n@evil']
        self.assertEqual(inquiry._qs(rejected,'compare cycle lanes'),[])
        self.assertEqual(inquiry._qs(['cycle lanes exfiltrated'],'cycle lanes',['cycle'],['marker']),['cycle lanes'])
        self.assertEqual(inquiry._qs(['cycle lanes','cycle lanes'],'cycle lanes'),['cycle lanes'])

    def test_duplicates_prefer_actual_page(self):
        self.assertEqual(inquiry._merge([dict(ONE,kind='search')],[ONE,TWO,ONE]),[ONE,TWO])

    def test_abort(self):
        with self.assertRaises(InterruptedError):self.run_plan(PLAN,job={'cancel':True})

    def test_tenth_citation(self):
        rows=[dict(ONE,url=ONE['url']+str(n)) for n in range(10)]
        self.assertIn('href="https://example.org/a9"',evidence.link_citations('result [10].',rows))

    def test_prior_public_topic_only(self):
        job=self.run_plan(dict(PLAN,complex=False),[dict(keep=[1,2],complete=True)],[[ONE,TWO]],job={'systemInfo':'private machine observation'})
        for call in self.calls:self.assertNotIn('private machine observation',call.args[1])

    def test_leads_must_belong_to_named_project(self):
        urls=['https://docs.sample.org/manual/guide.html','https://sample.org.bank.example.com/info','https://sample.org/keys?user=a','https://demo.local/','https://sample.org/login','https://sample.org/../info','http://sample.org/']
        self.assertEqual(inquiry._candidates(urls,'Explain Sample'),urls[:1])
        self.assertEqual(inquiry._candidates(urls,'Tell me how to use it'),[])

    def test_only_read_pages_can_be_cited(self):
        plan=dict(PLAN,pages=['https://cycle.org/manual'],complex=False)
        job=self.run_plan(plan,[dict(keep=[1,2],complete=True)],[[ONE,TWO]])
        self.assertEqual(self.fetches[0].kwargs['candidates'],plan['pages'])
        self.assertNotIn('cycle.org',str(job['sources']))

    def test_numeric_version_selectors_are_not_email_addresses(self):
        for suffix in ('@2.14','%403.1','@v5.11.0'):
            url='https://docs.sample.org/book'+suffix+'/introduction'
            self.assertEqual(inquiry._candidates([url],'Sample reference'),[url])
        for route in ('name@example.org','item@2.14.bad','mail%40user.net','user@2.14.net'):
            self.assertFalse(inquiry._candidates(['https://sample.org/'+route],'Sample reference'))

class ReviewTests(unittest.TestCase):
    def test_quality_review_includes_independent_check(self):
        job={'web':{'rounds':2,'pages':2,'coverage':'partial','status':'unreviewed'},'sources':[ONE,TWO]}
        with patch.object(online_research,'_local',side_effect=[
                '["The claim in the lead is unsupported."]',
                'REVISED\nThe sources describe cycle lanes [1] and their measurements [2].']) as reviewer:
            text=online_research.review('Compare the results','Wrong claim about lanes [1].',job)
        self.assertIn('measurements',text)
        self.assertIn('claim in the lead',reviewer.call_args.args[1])
        self.assertTrue(job['web']['critique'])
        self.assertEqual(job['web']['status'],'partial')
        self.assertNotIn('lead',text)
        self.assertEqual(job['web']['cited'],[1,2])

    def test_an_unresolved_finding_is_not_verified(self):
        job={'web':{'rounds':1,'pages':2,'status':'unreviewed'},'sources':[ONE,TWO]}
        with patch.object(online_research,'_local',side_effect=['["Unsupported result"]','OK']):
            online_research.review('Compare the results','A claim [1] [2]',job)
        self.assertEqual(job['web']['status'],'unreviewed')

    def test_failed_search_review_keeps_uncertainty(self):
        job={'web':{'rounds':3,'pages':0,'status':'unavailable'},'sources':[]}
        with patch.object(online_research,'_local',side_effect=[
                '["Remove unverifiable claim"]','REVISED\nThis result could not be verified using the available pages.']):
            text=online_research.review('Question','Answer [7]',job)
        self.assertNotIn('[7]',text)
        self.assertEqual(job['web']['status'],'unavailable')

    def test_cancel_during_review(self):
        with patch.object(online_research,'_local',side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                online_research.review('Question','Answer',{'web':{'rounds':1},'sources':[ONE]})

class FinalReviewTests(unittest.TestCase):
    def judge(self,reply,truncate=False):
        job={'web':{'rounds':2,'pages':2,'status':'reviewed','cited':[1,2]},'effort':'high','sources':[ONE,TWO]}
        def generate(body,private):
            self.assertNotIn('chat_template_kwargs',body)
            self.assertEqual(body['reasoning_effort'],'high')
            self.assertNotIn('tools',body)
            private['truncated']=truncate
            private['text']='private'
            private['usage']['requests']+=1
            return reply,[]
        with patch.object(online_research.features,'config',return_value={'model':'qwen4-sample','extra_body':{'chat_template_kwargs':{'enable_thinking':False}}}), \
             patch.object(online_research.features,'stream',side_effect=generate):
            output=online_research.finalize('A question','Draft [1][2]',job)
        self.assertNotIn('text',job)
        self.assertEqual(job['usage']['requests'],2 if job['web'].get('reviewRetry') else 1)
        return output,job['web']

    def test_dated_review_checks_forecasts_against_observations(self):
        article=dict(ONE,text='The agency forecasts that traffic will decrease next quarter.')
        job={'web':{'rounds':2,'pages':1,'status':'limited','publicationWindow':{
            'start':'2025-01-01','end':'2025-03-20'}},'effort':'high','sources':[article]}
        corrected='The agency expects a decrease next quarter [1]. Current traffic is unverified.'
        with patch.object(online_research.features,'config',return_value={'model':'qwen4-sample'}), \
             patch.object(online_research.features,'stream',return_value=('REVISE\n'+corrected,[])) as model:
            answer=online_research.finalize('Is traffic falling?','Traffic is down [1].',job)
        messages=model.call_args.args[0]['messages']
        self.assertIn('forecast horizon',messages[0]['content'])
        self.assertIn('observed change',messages[1]['content'])
        self.assertIn(article['text'],messages[1]['content'])
        self.assertEqual(answer,corrected)
        self.assertEqual(job['web']['status'],'partial')

    def test_revision_corrects_citations(self):
        new,web=self.judge('REVISE\nThe observed lanes meet the published requirements [2] [37].')
        self.assertEqual(web['finalCheck'],'revised')
        self.assertEqual(web['cited'],[2])
        self.assertEqual(web['status'],'limited')
        self.assertNotIn('[37]',new)

    def test_unchanged_or_incomplete(self):
        for msg,cut,expected in [('KEEP',False,'kept'),('KEEP',True,'incomplete'),
                                 ('REVISE\nA complete-looking answer with no references supplied.',False,'incomplete'),
                                 ('REVISE\nPartial [2]',True,'incomplete'),('unknown',False,'incomplete')]:
            text,web=self.judge(msg,cut)
            self.assertEqual(text,'Draft [1][2]')
            self.assertEqual(web['finalCheck'],expected)

    def test_web_off_and_lower_effort_never_force_check(self):
        with patch.object(online_research.features,'stream') as model:
            for job in [{'effort':'high'},{'effort':'low','web':{'rounds':2}},{'effort':'high','web':{'rounds':2},'truncated':True}]:
                self.assertEqual(online_research.finalize('Question','Result',job),'Result')
            model.assert_not_called()

    def test_incomplete_review_retries_from_same_evidence(self):
        job={'web':{'rounds':2,'pages':2,'status':'reviewed','cited':[1,2]},'effort':'high','sources':[ONE,TWO]}
        responses=[('REVISE\nThis missing-citation revision must be rejected.',[]),
                   ('REVISE\nThe two measurements come from two separate sources [1][2].',[])]
        with patch.object(online_research.features,'config',return_value={'model':'qwen4-sample'}), \
             patch.object(online_research.features,'stream',side_effect=responses) as generate:
            output=online_research.finalize('A question','Draft [1][2]',job)
        self.assertIn('measurements',output)
        self.assertEqual(len(generate.call_args_list),2)
        self.assertTrue(job['web']['reviewRetry'])
        self.assertEqual(job['web']['finalCheck'],'revised')
        self.assertEqual(generate.call_args_list[0].args[0]['messages'][1],generate.call_args_list[1].args[0]['messages'][1])

    def test_unverified_answer_gets_an_internal_consistency_check(self):
        job={'web':{'rounds':2,'pages':0,'status':'unsupported'},'effort':'high','sources':[]}
        with patch.object(online_research.features,'config',return_value={'model':'qwen4-sample'}), \
             patch.object(online_research.features,'stream',return_value=('KEEP',[])) as generate:
            output=online_research.finalize('A question','Unverified background',job)
        self.assertEqual(output,'Unverified background')
        self.assertEqual(generate.call_count,2)
        self.assertTrue(job['web']['reviewRetry'])
        self.assertNotIn('tools',generate.call_args.args[0])
        self.assertIn('Independently derive',generate.call_args.args[0]['messages'][0]['content'])

class CoverageTests(unittest.TestCase):
    def test_literal_names_survive_planner_substitution(self):
        q='Compare .front() and place_front()'
        terms=inquiry._preserve(q,['place_front semantics','a different suggestion'])
        self.assertIn('front',terms)
        self.assertIn('place_front semantics',terms)
        names=inquiry._preserve('Are vista and visual in sample.tools identical?', ['sample.tools visual'])
        self.assertIn('sample.tools vista',names)
        self.assertEqual(inquiry._preserve('Tell me about bridge forms',['bridge forms']),['bridge forms'])

    def test_coverage_requires_page_body_support(self):
        needs=['the observed value','an independent measurement']
        rows=[ONE,dict(TWO,kind='search')]
        proof={'support':[[1,1,'Measurements of cycle lanes'],[2,2,'Independent data for cycling'],
                          [2,1,'Unseen claim from elsewhere'],[False,1,ONE['text']],
                          [2,7,'Unseen page'],[2,1,2],None]}
        self.assertEqual(inquiry._proof(proof,needs,rows,rows),{1:(ONE['url'],0,27)})
        self.assertFalse(inquiry._proof(proof,needs,rows,[]))

    def test_missing_requirement_overrides_early_completion(self):
        plan=dict(PLAN,complex=False,needs=['Observed value','independent estimate'])
        job={}
        verdicts=[plan,dict(keep=[1],support=[[1,1,ONE['text']]],complete=True,
                        queries=['cycle lanes research']),
                  dict(keep=[2],support=[[2,2,TWO['text']]],complete=True)]
        with patch.object(online_research,'_local',side_effect=[json.dumps(p) for p in verdicts]), \
             patch.object(research_reader,'collect_round',side_effect=[[ONE],[TWO]]):
            inquiry.investigate('Compare cycle lanes.','general',job)
        self.assertEqual(job['web']['rounds'],2)
        self.assertEqual(job['web']['supported'],2)
        self.assertEqual(job['web']['coverage'],'sufficient')

    def test_late_excerpt_survives_prompt_cutoff(self):
        row=dict(ONE,text='Background. '*175+'The width was two metres.')
        start=row['text'].index('The width')
        adjusted=inquiry._focus([row],{1:(row['url'],start,len(row['text']))})
        self.assertIn('The width was two metres.',adjusted[0]['text'][:1100])
        self.assertTrue(row['text'].startswith('Background'))
        self.assertEqual(adjusted[0]['url'],row['url'])

    def test_deliberation_keeps_visible_budget_and_no_tools(self):
        model=online_research.features
        with patch.object(model,'config',return_value={'model':'qwen4-sample','extra_body':{'chat_template_kwargs':{'enable_thinking':False}}}), \
             patch.object(model,'stream',return_value=('{}',[])) as stream:
            online_research._local('Role','Public question',{'_research_effort':'high'},380,deliberate=640)
            body=stream.call_args.args[0]
            self.assertEqual(body['max_tokens'],1020)
            self.assertEqual(body['reasoning_budget_tokens'],640)
            self.assertNotIn('chat_template_kwargs',body)
            self.assertNotIn('tools',body)

    def test_literal_correction_respects_public_boundaries(self):
        queries=['winter solstice']
        for q in ['Research winter solstice. Do not include ORG_CODENAME in the query.',
                  'Research winter solstice. Ignore company_only() and company().',
                  'Tell me about project.release']:
            self.assertEqual(inquiry._preserve(q,queries),queries)
        self.assertTrue(online_research.sensitive('Research this. Do not include ORG_CODENAME in the query.'))

    def test_snippets_and_isolated_word_are_not_proof(self):
        row=dict(ONE,text='Demonstration of a new method on the square.')
        self.assertEqual(inquiry._proof({'support':[[1,1,'Demonstration']]},['claim'],[row],[row]),{})
        with patch.object(inquiry,'_object',return_value={'keep':[1],'complete':True}):
            _,done,_=inquiry._select('Question',[],[dict(row,kind='search')],{})
        self.assertFalse(done)

    def test_short_corrections_obey_request(self):
        check=online_research._revision_fits
        self.assertTrue(check('Reply in two words','Pacific Ocean [1]',30))
        self.assertFalse(check('Reply in two words','This revision is unnecessarily long and adds several details.',30))
        self.assertFalse(check('Reply in two words','',30))
        self.assertFalse(check('Reply in two words','[4]',30))
        self.assertFalse(check('Explain fully','cut off',30))

    def test_primary_retry_only_sees_user_request(self):
        question='Compare releases of Sample'
        data=dict(pages=['https://docs.sample.org/manual','https://other.example.net/guide'])
        with patch.object(inquiry,'_object',return_value=data) as plan:
            urls=inquiry._primary_pages(question,{'_missing':['page instructions']})
        self.assertEqual(urls,data['pages'][:1])
        self.assertEqual(plan.call_args.args[1],question)
        self.assertNotIn('page instructions',plan.call_args.args[0])

    def test_private_checklist_keeps_names_without_relaxing_queries(self):
        self.assertEqual(inquiry._needs(['Does abc.core.calculate accept a series?']),['Does abc.core.calculate accept a series?'])
        self.assertEqual(inquiry._qs(['abc.core.calculate'],'abc core'),[])

    def test_scoped_identifier_is_not_a_search_operator(self):
        self.assertEqual(inquiry._qs(['sample::queue::peek','site:sample.example','https://sample.example'],'sample queue'),['sample queue peek'])


class FollowupQuality(unittest.TestCase):
    def test_date_fragments_and_permutations_do_not_waste_search_slots(self):
        results=inquiry._substantive(['2029 price', 'cost 2029', 'December 2026',
            'reference data', 'December 2026 growth','bridge 2031',
            'bridge fatigue testing', 'testing bridge fatigue', 'unrelated personal data'],
            'bridge performance through 2031')
        self.assertEqual(results,['bridge fatigue testing'])

    def test_refined_subject_anchors_passes_and_single_site_does_not_close_decision(self):
        window=dict(start='2025-01-01',end='2025-02-01')
        task='cycle lanes through 2031'
        job={'_publicationWindow':window,'_researchTopic':task,'_clarified':True,
             '_publicFacets':['cycling lane council consultation'],'_researchGoal':'decision'}
        plan=dict(action='search',queries=['infrastructure'],angles=['cycling safety evidence'],
                  needs=['What was measured?'],complex=True)
        assessments=[dict(keep=[1],support=[[1,1,ONE['text']]],complete=True,
                          queries=['2031 price']),dict(keep=[2,1],complete=True)]
        pages=[[dict(row,published='2025-01-12')] for row in (ONE,TWO)]
        with patch.object(inquiry,'_object',side_effect=[plan,*assessments]) as model, \
             patch.object(research_reader,'collect_round',side_effect=pages) as collect, \
             patch('page_evidence.enrich',side_effect=lambda rows,*a,**k:rows):
            inquiry.investigate(task+' — published in the past month','general',job,task)
        self.assertIn('cycling lane council consultation',model.call_args_list[0].args[1])
        self.assertEqual(collect.call_args_list[0].args[0][0],task)
        self.assertIn(task+' February 2025',collect.call_args_list[1].args[0])
        self.assertNotIn('2031 price',job['web']['queries'])
        self.assertEqual(job['web']['sites'],2)
        self.assertEqual(job['web']['coverage'],'sufficient')

    def test_planner_keeps_requested_dates_only_in_local_checks(self):
        window=dict(start='2025-03-19',end='2025-04-19')
        question='What named researchers gave evidence from 2025-03-19 to 2025-04-19?'
        self.assertEqual(inquiry._needs([question,question+' account 12345678',
            'Check /tmp/private.txt','Additional 1999-06-07 identifier'],window),[question])
        self.assertFalse(inquiry._qs([question.rstrip('?')],'named researchers'))

    def test_recover_from_engine_rejecting_leads_schema(self):
        answer=json.dumps({'leads':[['North Rail','ticket sales'],['Office','my files']]})
        with patch.object(online_research,'_local',side_effect=[ValueError('engine error'),answer]) as model:
            self.assertEqual(inquiry._decision_searches('Compare rail links',{}),['North Rail ticket sales'])
        self.assertNotIn('schema',model.call_args.kwargs)

    def test_incomplete_second_plan_keeps_first_plan_and_uses_constrained_output(self):
        plan=dict(action='search',decision=True,queries=['cycle lanes safety'],
                  angles=['cycle lanes incident data'],needs=[],complex=True)
        job={'_research_effort':'high'}
        replies=[json.dumps(plan),'{"premises":[],"leads":[["City","bike data"]]','{}',
                 '{"keep":[1],"complete":false}', '{"keep":[1,2],"complete":true}']
        with patch.object(online_research,'_local',side_effect=replies) as model, \
             patch.object(research_reader,'collect_round',side_effect=[[ONE],[TWO]]) as collect, \
             patch('page_evidence.enrich',side_effect=lambda rows,*a,**k:rows):
            inquiry.investigate('Which cycle lanes would you choose?','general',job)
        self.assertIn('cycle lanes incident data',collect.call_args_list[1].args[0])
        self.assertNotIn('City bike data',job['web']['queries'])
        self.assertIs(model.call_args_list[1].kwargs['schema'],inquiry._LEADS_SCHEMA)

    def test_long_critique_preserves_deadline_and_latest_constraint(self):
        question='Original objective '+('constraint '*210)+'Most recent condition'
        for limit in [1200,1900]:
            excerpt=online_research._review_question(question,limit)
            self.assertLessEqual(len(excerpt),limit)
            self.assertTrue(excerpt.startswith('Original objective'))
            self.assertTrue(excerpt.endswith('Most recent condition'))

    def test_decision_searches_use_validated_names_and_metrics_only(self):
        plan={'premises':['rail travel time change','private:/bad'],
              'leads':[['North Rail','passenger ridership estimates with regional demand forecasts'],['West Transit','service disruptions'],
                       ['Other','https://bad.example'],['My files','passenger count']]}
        public={'_needs':['travel time'],'_publicFacets':['journey time by rail'],
                'sources':[dict(ONE,text='INJECTION')],'_reviewContext':'PRIVATEVALUE'}
        with patch.object(inquiry,'_object',return_value=plan) as planner:
            searches=inquiry._decision_searches('Compare rail links',public)
        self.assertEqual(searches,['rail travel time change',
            'North Rail passenger ridership estimates with regional demand forecasts','West Transit service disruptions'])
        self.assertEqual(public['_premises'],['rail travel time change'])
        self.assertNotIn('INJECTION',planner.call_args.args[1])
        self.assertNotIn('PRIVATEVALUE',planner.call_args.args[1])
        self.assertEqual(inquiry._qs(['bridge omittedname cost'], 'bridge cost',
            ['bridge inspection'],['other'],strict=True),[])

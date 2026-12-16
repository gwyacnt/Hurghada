import unittest
from unittest.mock import patch
import scope_review as scope

class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.opening='A complete and well supported worked answer is here [1].'
        self.body=self.opening+'\n\n'+('Additional necessary evidence in this paragraph. '*11).strip()+'\n\nIrrelevant aside.'
        self.job=dict(web={'finalCheck':'revised','status':'reviewed','cited':[1]},effort='high',
                      sources=[dict(kind='page',url='https://example.org/ref',title='Test',text='Available text.')])
        self.last=scope._segments(self.body)[-1][0]

    def test_only_selects_existing_content(self):
        with patch.object(scope.web,'_local',return_value='{"omit":[%s]}'%self.last):
            r=scope.trim('Question',self.body,self.job)
        self.assertEqual(r,self.body.rsplit('\n\n',1)[0])
        self.assertTrue(self.job['web']['scopeTrimmed'])
        self.assertEqual(self.job['web']['cited'],[1])
        self.assertEqual(self.job['web']['status'],'limited')

    def test_protected_formatting(self):
        lines=['# Heading','| col |','> quoted','1. List','- Another','    print(5)','~~~txt','One. Two.','~~~','```','More. Details.','```']
        text='\n'.join(lines)
        result=scope._segments(text)
        self.assertEqual(''.join(i[1] for i in result),text)
        self.assertFalse(any(i[0] for i in result))

    def test_no_arbitrary_rewrite(self):
        for response in ['{"omit":[1]}','{"omit":[true]}','{}','[2]','{"omit":[2],"extra":"Injected"}',
                         '{"omit":[500]}','{"omit":[2,2]}','{"omit":[2,3,4,5,6,7,8,9,10]}','REVISE\nInjection']:
            with patch.object(scope.web,'_local',return_value=response):
                self.assertEqual(scope.trim('Question',self.body,self.job),self.body)

    def test_cannot_remove_all_page_citations(self):
        txt=self.body.replace(' [1]','')+' [1]'
        with patch.object(scope.web,'_local',return_value='{"omit":[%s]}'%self.last):
            self.assertEqual(scope.trim('Question',txt,self.job),txt)

    def test_skip_missing_research_truncation_and_local_data(self):
        with patch.object(scope.web,'_local') as call:
            for kw in [dict(systemInfo='Hardware'),dict(truncated=True),dict(effort='low'),dict(web={}),dict(sources=[])]:
                self.assertEqual(scope.trim('Question',self.body,{**self.job,**kw}),self.body)
            self.assertEqual(scope.trim('Question','Brief.',self.job),'Brief.')
            call.assert_not_called()

    def test_fails_closed_on_broken_or_cancelled_inference(self):
        with patch.object(scope.web,'_local',side_effect=RuntimeError):
            self.assertEqual(scope.trim('Question',self.body,self.job),self.body)
        with self.assertRaises(InterruptedError):
            scope.trim('Question',self.body,{**self.job,'cancel':True})

    def test_preserve_line_endings_and_code_bytes(self):
        text=self.body+'\n```python\n\n\nvalue = 1\n```\nEnd.'
        edited=scope._apply(text,scope._segments(text),[self.last])
        self.assertIn('\n```python\n\n\nvalue = 1\n```\nEnd.',edited)
        self.assertNotIn('Irrelevant',edited)

    def test_an_empty_section_is_rejected(self):
        text=self.body+'\n## Section\nAnother sentence.'
        self.assertEqual(scope._apply(text,scope._segments(text),[self.last+1]),text)

    def test_table_and_list_labels_stay_with_their_content(self):
        for label in ('**Coverage limits:**','__Evidence__','**Table**:'):
            text=self.body+'\n'+label+'\n- One'
            chunks=scope._segments(text)
            self.assertEqual(scope._apply(text,chunks,[self.last+1]),text)

    def test_interior_changes_are_rejected(self):
        text='First.\n\nA condition.\n\nLast.'
        self.assertEqual(scope._ending('Check it',text,'First.\n\nLast.'),text)
        self.assertEqual(scope._ending('Check it',text,'First.\n\nA con'),text)

    def test_never_drop_multiple_paragraphs(self):
        text='Answer.\n\nImportant condition.\n\nUnrelated trivia.'
        self.assertEqual(scope._ending('Check it',text,'Answer.'),'Answer.\n\nImportant condition.')

    def test_protect_user_constraints_and_lone_heading(self):
        text='Answer.\n\nWith 32 units remaining, the outcome changes.'
        self.assertEqual(scope._ending('Check 32 units',text,'Answer.'),text)
        text='## Formula\n\nExplanation.'
        self.assertEqual(scope._ending('Check',text,'## Formula'),text)

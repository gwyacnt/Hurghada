"""Model plans carry intent, never executable arguments or access grants."""
import json
import unittest
from unittest.mock import patch, MagicMock

import intake


class Intake(unittest.TestCase):
    def test_normalize_flat_and_nested(self):
        text='Find a photo of Lake Superior taken in 2011. Add mist then animate the scene.'
        flat=dict(steps=['photo','edit','animate'],subject='Lake Superior',year=2011,
                  still='Add mist.',motion='Pan slowly.')
        nested={'steps':[
            {'action':'photo','subject':'Lake Superior','year':'2011','url':'file:///untrusted'},
            {'type':'edit','still':'Add mist.','files':['arbitrary'],'model':'forged'},
            {'action':'animate','motion':'Pan slowly.'},'answer']}
        self.assertEqual(intake.validate(nested,text),flat)
        self.assertEqual(intake.validate(dict(flat,steps=['film','draw','photo']),text),flat)

    def test_only_allowed_capabilities_and_parameters(self):
        for steps in [['desktop_python'],['answer','edit'],[],['edit']*2,['edit','draw'],
                      ['animate','film'],[{}],[None],['photo',{'action':[]}]]:
            with self.subTest(steps=steps),self.assertRaises(ValueError):
                intake.validate(dict(steps=steps),'')
        result=intake.validate(dict(steps=['photo','animate'],subject='Invented name',year=2010,
            motion='load <lora:fake>',shape='/tmp/a',seconds=600,sound='arbitrary',
            tools=True,_desktop=True,engine='unselected'),'Find a photo of Jupiter taken in 2004.')
        self.assertEqual(result,dict(steps=['photo','animate'],subject=''))
        self.assertEqual(intake.validate(dict(steps=['answer'],experts=['code','data','code',{},'arbitrary',
             'writing','science'],tool_calls=[{}]),''),dict(steps=['answer'],experts=['code','data','writing']))

    def test_ambiguous_dates_require_clarification(self):
        plan={'steps':['photo'],'subject':'Jupiter'}
        self.assertTrue(intake.validate(plan,'Photo of Jupiter taken in 2014')['confirmYear'])
        self.assertTrue(intake.validate(dict(plan,year=1981),'Jupiter in 2014')['confirmYear'])
        self.assertNotIn('confirmYear',intake.validate(plan,'Find a photo of Jupiter'))

    @staticmethod
    def response(data,status=200,**fields):
        response=MagicMock()
        response.__enter__.return_value=response
        response.status_code=status
        message={'content':json.dumps(data),**fields}
        response.json.return_value=dict(choices=[dict(message=message)],usage=dict(prompt_tokens=21,completion_tokens=12))
        return response

    def test_no_model_selected_tools_repair_and_metering(self):
        raw=dict(steps=['edit'],title='Change wallpaper')
        job={}
        with patch.object(intake.f,'config',return_value={'model':'resident'}),patch.object(
                intake.f,'engine_request',side_effect=[self.response(raw,tool_calls=[{'name':'bad'}]),self.response(raw)]) as send:
            result,title=intake.decide('Please change wallpaper on Image 1.',1,False,True,job)
            self.assertEqual(result,{'steps':['edit']})
            self.assertEqual(title,'Change wallpaper')
            self.assertEqual(job['usage'],dict(input=42,output=24,requests=2))
            body=send.call_args.args[-1]
            self.assertNotIn('tools',body)
            self.assertEqual(body['model'],'resident')
            self.assertEqual(body['response_format']['type'],'json_schema')

    def test_video_defaults_and_branch_context(self):
        response=self.response({'steps':['animate'],'seconds':20,'sound':'silent'})
        job={'_priorTopic':'Earlier design'}
        with patch.object(intake.f,'config',return_value={'model':'resident'}),patch.object(
                intake.f,'engine_request',return_value=response) as request,patch.object(
                intake.media_intent,'_classify',return_value='DEFAULT DEFAULT'):
            self.assertEqual(intake.decide('Animate this.',0,True,False,job)[0],dict(steps=['animate']))
            sent=json.loads(request.call_args.args[-1]['messages'][-1]['content'])
            self.assertEqual(sent['previous_user_topic'],'Earlier design')

    def test_fallback_and_cancellation(self):
        with patch.object(intake.f,'config',return_value={'model':'resident'}),patch.object(
                intake.f,'engine_request',return_value=self.response({'steps':['shell']})) as request:
            with self.assertRaises(InterruptedError):intake.decide('Question',1,False,False,{'cancel':True})
            request.assert_not_called()
            with self.assertRaisesRegex(ValueError,'images'):intake.decide('Image 1',1,False,True,{})
            self.assertEqual(intake.decide('Question',0,False,False,{})[0]['steps'],['answer'])

    def test_support_older_local_servers(self):
        with patch.object(intake.f,'config',return_value={'model':'resident'}),patch.object(
                intake.f,'engine_request',side_effect=[self.response({},400),self.response({'steps':['answer']})]) as request:
            self.assertEqual(intake.decide('Question',0,False,False,{})[0]['steps'],['answer'])
            self.assertEqual(request.call_args.args[-1]['response_format'],{'type':'json_object'})

    def test_image_plan_recovery_keeps_order_and_typed_fields(self):
        plan=dict(steps=['edit'],base=1,portraitTransfer='destination',language='nl')
        with patch.object(intake.f,'config',return_value={'model':'resident'}),patch.object(
                intake.f,'engine_request',side_effect=[self.response({}), self.response(dict(steps=['edit'])),
                self.response(plan)]) as request:
            self.assertEqual(intake.decide('Image 2 naar Image 1',2,False,True,{})[0],plan)
            body=request.call_args.args[-1]
            self.assertIn('minimal JSON',body['messages'][0]['content'])
            self.assertNotIn('tools',body)
            self.assertEqual(request.call_count,3)

    def test_retry_local_connection_only_before_planning(self):
        error=intake.requests.ConnectionError()
        with patch.object(intake.f,'config',return_value={'model':'resident'}),patch.object(
                intake.f,'engine_request',side_effect=[error,self.response(dict(steps=['answer'])),error,error]):
            self.assertEqual(intake.decide('Image 1?',1,False,True,{})[0],dict(steps=['answer']))
            with self.assertRaisesRegex(ValueError,'unavailable'):
                intake.decide('Image 1?',1,False,True,{})

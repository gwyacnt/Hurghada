"""Research routing with isolated chats, fake providers, and no desktop I/O."""
from contextlib import ExitStack, closing
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import chat
import control
import features
import host_specs
import importer
import online_research
import server
import shop_intent
import shopping

QUERY='Inspect this computer and find me the best deal on a 96 GB DDR5 RAM upgrade.'
INVENTORY=dict(board='Sample board',slot_count=2,populated_count=2,installed_bytes=32*2**30,
               modules=[dict(memory_type='DDR5',form_factor='DIMM',size_bytes=16*2**30,
                             part_number='LABKIT-FAKE',configured_mts=5200)]*2)


class TestRoutes(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        home=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(chat,'DB',home/'local.sqlite'))
        stack.enter_context(patch.object(features,'DATA',home))
        stack.enter_context(patch.object(features,'config',return_value={'model':'fixture','name':'Fixture','tools':True}))
        stack.enter_context(patch.object(features,'online',return_value=True))
        self.model=stack.enter_context(patch.object(features,'stream',return_value=('Fixture reply',[])))
        self.lookup=stack.enter_context(patch.object(online_research,'research'))
        self.offers=stack.enter_context(patch.object(shopping.offers,'discover',return_value=[]))
        self.pc=stack.enter_context(patch.object(control,'run',return_value=('hardware sample',None)))
        self.inventory=stack.enter_context(patch.object(host_specs,'memory_inventory',return_value=INVENTORY))
        stack.enter_context(patch('product_specs.board_reference',return_value=None))
        chat.init()
        self.c=stack.enter_context(closing(chat.connect()))
        with self.c:self.c.execute("INSERT INTO desktop_default VALUES(1,'full')")

    def send(self,text,cid=None,**changes):
        request=dict(text=text,id=cid,_desktop=True)
        request.update(changes)
        ticket=server.api(self.c,'send',request)
        job=chat.jobs[ticket['job']]
        for _ in range(250):
            if job['done']:break
            time.sleep(.01)
        self.assertTrue(job['done'])
        self.assertNotIn('error',job)
        return job

    def test_pc_and_region_then_shop(self):
        self.assertEqual(chat.preferences(self.c)['web'],'on')
        a=self.send(QUERY)
        self.assertIn('Where should I search',a['text'])
        self.assertTrue(a['trace']['web']['pending'])
        self.assertEqual(a['tools'],['system_info'])
        self.offers.assert_not_called()
        b=self.send('Any EU country',a['chat'])
        self.assertEqual(b['web']['status'],'no_offers')
        spec=self.offers.call_args.args[0]
        self.assertEqual((spec.target,spec.region,spec.sticks,spec.form),(96,'EU',2,'DIMM'))
        self.assertNotIn('LABKIT',spec.keywords())
        self.assertNotIn('hardware sample',str(b['web']))
        self.assertNotIn('€',b['text'])
        self.assertEqual(b['tools'],['system_info'])
        self.assertEqual(self.pc.call_count,2)
        self.lookup.assert_not_called()

    def test_no_context_bleed_or_secret(self):
        a=self.send(QUERY)
        self.send('Any EU country')
        self.send('What is the capital of Germany?',a['chat'])
        self.offers.assert_not_called()
        self.send('No internet, please. '+QUERY+' In Germany')
        self.offers.assert_not_called()

    def test_web_preference_and_mobile(self):
        self.send(QUERY+' In Belgium',web='off')
        self.offers.assert_not_called()
        self.pc.reset_mock()
        a=self.send(QUERY+' In Belgium',_desktop=False)
        self.assertFalse(a.get('systemInfo'))
        self.pc.assert_not_called()
        self.inventory.assert_not_called()
        server.api(self.c,'preferences',{'web':'off'})
        self.send(QUERY+' In Belgium',web='on')
        self.offers.assert_not_called()

    def test_general_search_after_inspection(self):
        def read(text,setting,mode,job,previous):
            self.assertEqual(text,'search online for official release notes.')
            job['web']=dict(query='release notes',status='unavailable')
        self.lookup.side_effect=read
        a=self.send('Check this PC and then search online for official release notes.')
        self.lookup.assert_called_once()
        self.assertEqual(a['tools'],['system_info'])
        request=self.model.call_args.args[0]
        self.assertIn('hardware sample',request['messages'][-1]['content'])
        self.assertNotIn('tools',request)

    def test_region_after_legacy_failed_answer(self):
        with self.c:
            self.c.execute("INSERT INTO chats VALUES('existing','Old',NULL,0,0,'local',NULL)")
            importer.append(self.c,'existing','user',QUERY)
            importer.append(self.c,'existing','assistant','No prices available')
        self.send('Across the EU','existing')
        self.assertEqual(self.offers.call_args.args[0].region,'EU')

    def test_unsafe_link_never_exposes_native_tools(self):
        a=self.send('Offline only, look at https://localhost/private/item')
        self.assertEqual(a['web']['status'],'skipped')
        self.assertNotIn('tools',self.model.call_args.args[0])
        self.pc.assert_not_called()
        self.lookup.assert_not_called()

    def test_explicit_public_lookup_survives_local_planner_abstention(self):
        self.model.return_value=('LOCAL',[])
        self.assertEqual(online_research.plan('Search online for bridge engineering','on','general',{}),'bridge engineering')
        self.assertEqual(online_research.plan('Search online for my password','on','general',{}),'')

    def test_model_tokens_are_not_countries(self):
        self.assertEqual(shop_intent.market('Orbit MX Master 3S'),'')
        self.assertEqual(shop_intent.market('Shop in NL'),'NL')
        self.assertEqual(shop_intent.market('DE'),'DE')

import unittest
from unittest.mock import patch

import number_review as review


class NumberReviewTests(unittest.TestCase):
    def setUp(self):
        self.data=dict(text='Compute the total distance.', _auto=True, _modelProfile='normal',
                       _experts=['science'], _language='en')
        self.answer='Total distance\n\n20 m/s × 8 s = 140 m'
        self.revised=self.answer.replace('140','160')
        self.model=self.enterContext(patch.object(review.online_research,'_local',return_value=self.revised))

    def test_one_correction(self):
        job={}
        self.assertEqual(review.review(self.data,self.answer,job),self.revised)
        self.model.assert_called_once()
        self.assertEqual(job['stage'],'Checking arithmetic')

    def test_abstain(self):
        for d in [dict(_auto=False),dict(_modelProfile='unrestricted'),dict(_experts=['writing']),
                  dict(_resume='earlier'),dict(text='Return only the number.')]:
            self.assertEqual(review.review({**self.data,**d},self.answer,{}),self.answer)
        self.assertEqual(review.review(self.data,self.revised,{}),self.revised)
        self.model.assert_not_called()

    def test_rejection_and_cancellation(self):
        for result in ('','A new answer without the result.',self.answer,'160 m https://example.invalid'):
            self.model.return_value=result
            self.assertIn('→ 160 m',review.review(self.data,self.answer,{}))
        with self.assertRaises(InterruptedError):
            review.review(self.data,self.answer,{'cancel':True})

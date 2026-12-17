"""Chained and single renders with real private file locks and a fake engine."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import fcntl
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

import media_render as render


class RenderBatchTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.generated = root / 'generated'
        self.gate = root / 'inference.gate'
        self.enterContext(patch.multiple(render.f, DATA=root, GENERATED=self.generated))
        self.service = self.enterContext(patch.object(render.f, 'service', return_value=True))
        self.job = {}
        self.events = []
        self.notify = self.events.append

    def assert_released(self):
        with self.gate.open('a') as second:
            fcntl.flock(second, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(list(self.generated.glob('.render-*')), [])

    def assert_one_pause(self):
        self.assertEqual(self.service.call_args_list, [call('is-active'), call('stop'), call('start')])
        self.assert_released()

    def test_batch_keeps_lock_but_each_step_has_private_scratch_space(self):
        with render.batch(self.notify, self.job):
            with render.session('first', self.notify, self.job) as still:
                self.assertEqual((still / 'prompt.txt').read_text(), 'first')
                (still / 'result.png').write_bytes(b'fixture')
            self.assertFalse(still.exists())
            with self.gate.open('a') as second, self.assertRaises(BlockingIOError):
                fcntl.flock(second, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with render.session('second', self.notify, self.job) as clip:
                self.assertNotEqual(still, clip)
                self.assertEqual((clip / 'prompt.txt').read_text(), 'second')
                self.assertFalse((clip / 'result.png').exists())
            self.assertEqual(self.service.call_args_list, [call('is-active'), call('stop')])
        self.assert_one_pause()
        self.assertEqual(self.events, ['Making room on the GPU…', 'Restoring your chat model…'])

    def test_nested_steps_still_validate_before_running(self):
        with render.batch(self.notify, self.job):
            with self.assertRaisesRegex(ValueError, 'inline'), render.session('<image:x>', self.notify, self.job):
                self.fail('unexpected renderer')
            with patch.object(render.shutil, 'disk_usage') as disk:
                disk.return_value.free = 0
                with self.assertRaisesRegex(ValueError, '512 MiB'), render.session('ok', self.notify, self.job):
                    self.fail('unexpected renderer')
        self.assert_one_pause()

    def test_cancel_and_failure_restore_the_engine_and_remove_temporary_files(self):
        for error in (InterruptedError, RuntimeError):
            self.service.reset_mock()
            self.job.clear()
            with self.assertRaises(error), render.batch(self.notify, self.job):
                with render.session('test', self.notify, self.job):
                    if error is InterruptedError:
                        self.job['cancel'] = True
                    else:
                        raise error('fixture')
            self.assert_one_pause()

    def test_new_and_cancelled_jobs_cannot_borrow_the_gate(self):
        with render.batch(self.notify, self.job):
            with self.assertRaisesRegex(ValueError, 'Another task'), render.batch(self.notify, {}):
                self.fail('different job bypassed the gate')
            with self.assertRaises(InterruptedError), render.batch(self.notify, {'cancel': True}):
                self.fail('cancelled job entered a batch')
            context = copy_context()
            def attempt():
                with render.batch(self.notify, self.job):
                    self.fail('parallel worker borrowed the gate')
            with ThreadPoolExecutor(1) as pool, self.assertRaisesRegex(ValueError, 'Another task'):
                pool.submit(context.run, attempt).result(timeout=3)
        self.assert_one_pause()
        self.service.reset_mock()
        def fresh_batch():
            with render.batch(self.notify, self.job):
                pass
        context.run(fresh_batch)
        self.assert_one_pause()

    def test_gate_conflict_restores_previous_service_state(self):
        with self.gate.open('a') as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, 'Another task'), render.session('ok', self.notify, self.job):
                self.fail('busy gate should fail closed')
        self.assert_one_pause()

    def test_an_inactive_chat_engine_stays_off(self):
        self.service.return_value = False
        with render.batch(self.notify, self.job):
            for prompt in ('one', 'two'):
                with render.session(prompt, self.notify, self.job):
                    pass
        self.service.assert_called_once_with('is-active')
        self.assert_released()

    def test_restart_warning_and_progress_callback_failure(self):
        self.service.side_effect = [True, True, OSError('fixture')]
        def notify(stage):
            if stage.startswith('Restoring'):
                raise InterruptedError()
        with self.assertRaises(InterruptedError), render.batch(notify, self.job):
            pass
        self.assertTrue(self.job['restartWarning'])
        self.assert_one_pause()


if __name__ == '__main__':
    unittest.main()

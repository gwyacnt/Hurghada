"""Synthetic prompts only. Tests exercise selection without a model or network."""
import unittest
from urllib.parse import urlsplit

from technical_refs import select_sources


class OfflineReferences(unittest.TestCase):
    def urls(self, text, previous=''):
        return [s['url'] for s in select_sources(text, previous)]

    def test_primary_wake_sources(self):
        expected = [
            'https://tailscale.com/blog/wake-on-lan-tailscale-upsnap',
            'https://manpages.debian.org/trixie/wakeonlan/wakeonlan.1.en.html',
            'https://docs.amd.com/r/en-US/am011-versal-acap-trm/Magic-Packet-Events',
        ]
        for q in ('WoL', 'Wake-on-LAN with Tailscale', 'wake on lan', 'Wake‑on‑LAN',
                  'wakeonlan', 'Can I wake a server remotely?', 'How do magic packets work?'):
            with self.subTest(q=q):
                self.assertEqual(self.urls(q), expected)
        for q in ('How would this work over Tailscale?', 'And with Tailscale?',
                  'Does it require a tailnet?', 'What about the Pi?', 'Can it work over SSH?',
                  'Does it have to run Tailscale?', 'Can I use a Raspberry Pi with Tailscale?',
                  'Does the desktop have to be on the tailnet?'):
            with self.subTest(q=q):
                self.assertEqual(self.urls(q, 'Explain WoL briefly.'), expected)

    def test_specific_subject_wins(self):
        for q, url_part in (
            ('Compare apt update with apt upgrade', '/apt/apt.8.'),
            ('Why use a Python virtual environment?', '/library/venv.html'),
            ('How do I undo a Git commit?', '/git-revert'),
            ('How do I unstage a file in Git?', '/git-restore'),
            ('How are Docker ports mapped?', '/port-publishing/'),
            ('What does systemctl enable do?', '/systemctl.1.'),
            ('Read logs for a Linux service', '/journalctl.1.'),
            ('How does SSH work?', 'openbsd.org/ssh.1'),
            ('What is Tailscale?', '/concepts/what-is-tailscale'),
            ('Compare Tailscale SSH with OpenSSH.', '/features/tailscale-ssh'),
        ):
            with self.subTest(q=q):
                self.assertIn(url_part, self.urls(q, 'Explain Wake-on-LAN.')[0])

    def test_context_is_explicit(self):
        self.assertFalse(self.urls('How does this work?'))
        self.assertTrue(self.urls('How does this work?', 'Explain a Python venv.'))
        self.assertEqual(self.urls('What is Tailscale?', 'How does WoL work?'), self.urls('What is Tailscale?'))
        self.assertEqual(self.urls('How does Tailscale work?', 'How does WoL work?'), self.urls('What is Tailscale?'))

    def test_no_match(self):
        for q in ('', ' ', 'That was helpful.', 'How do I bake bread?', 'Is this word spelled correctly?',
                  'Apt metaphor or mixed metaphor?', 'How can I wake up earlier?', 'How busy is the port?',
                  'What services does the hotel offer?', 'Why is a snake called a python?', 'What is git?',
                  'I installed Tailscale. Solve a math problem.',
                  'Explain Debian', 'I installed Docker.', 'Translate the phrase Wake-on-LAN.',
                  'Write a poem about SSH', 'How do I remove a coffee stain?', 'A wolf on a LAN'):
            with self.subTest(q=q):
                self.assertEqual(self.urls(q, 'Explain a magic packet.'), [])

    def test_records_are_independent(self):
        for q in ('wol', 'apt upgrade', 'venv', 'git restore', 'Docker ports', 'systemctl', 'Tailscale SSH'):
            rows = select_sources(q)
            self.assertTrue(1 <= len(rows) <= 3)
            self.assertEqual(len(set(self.urls(q))), len(rows))
            for row in rows:
                self.assertEqual(set(row), {'title', 'url', 'text', 'kind'})
                self.assertEqual(row['kind'], 'offline')
                parts = urlsplit(row['url'])
                self.assertTrue(parts.scheme == 'https' and parts.netloc and parts.path)
                self.assertTrue(row['title'] and 0 < len(row['text']) < 500)
            rows[0]['text'] = ''
            self.assertTrue(select_sources(q)[0]['text'])

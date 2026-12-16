"""Small, offline reference shelf. Match user questions without sending or storing them."""
import re
import unicodedata


# Each entry is an editorial summary of the linked primary source, not a live lookup.
_REFS = {
    'relay': (
        'Tailscale · Remote Wake-on-LAN with a Raspberry Pi',
        'https://tailscale.com/blog/wake-on-lan-tailscale-upsnap',
        'Tailscale carries a private request to an always-on helper, such as a Raspberry Pi '
        'on the PC’s Ethernet broadcast network. The helper sends the local Wake-on-LAN packet. '
        'Tailscale routes IP traffic and does not carry that Ethernet broadcast across the tailnet. '
        'This needs no router port forwarding. The PC need not join the tailnet to wake. '
        'Access after startup is a separate connection that needs its own route and authorization.'),
    'wake': (
        'Debian · wakeonlan manual',
        'https://manpages.debian.org/trixie/wakeonlan/wakeonlan.1.en.html',
        'The byte pattern can use different transports. Debian wakeonlan uses UDP port 9 '
        'and 255.255.255.255 by default. If missing, install with sudo apt install wakeonlan. '
        'Run wakeonlan with a colon-separated MAC as an ordinary user. No sudoers change. '
        'Option -i chooses a broadcast destination on a connected LAN. It cannot by itself '
        'cross routers. The adapter needs standby power and wake support in the selected power state.'),
    'magic': (
        'AMD · Magic Packet Events',
        'https://docs.amd.com/r/en-US/am011-versal-acap-trm/Magic-Packet-Events',
        'A magic packet contains six 0xFF bytes followed immediately by 16 copies of the '
        'target MAC address. AMD documents an Ethernet controller that checks the frame '
        'and address and detects this pattern when wake events are enabled. '
        'Check the target system’s own documentation for supported power states.'),
    'tailscale': (
        'Tailscale · How the private network works',
        'https://tailscale.com/docs/concepts/what-is-tailscale',
        'A tailnet is a private network of connected devices. Tailscale uses WireGuard to '
        'encrypt traffic end to end and connects peers directly when possible. Access '
        'policies control which devices and services a user can reach.'),
    'tssh': (
        'Tailscale · Tailscale SSH',
        'https://tailscale.com/docs/features/tailscale-ssh',
        'Ordinary SSH can run over a Tailscale connection. Enabling Tailscale SSH on the '
        'destination makes Tailscale handle tailnet connections to port 22 using tailnet '
        'identity and access rules. SSH connections outside the tailnet still use the '
        'host’s SSH server and its own configuration.'),
    'ssh': (
        'OpenBSD · OpenSSH client manual',
        'https://man.openbsd.org/ssh.1',
        'SSH provides an encrypted remote shell or runs a command on a remote host. '
        'The client checks the server’s host key and the server authenticates the user. '
        'With public-key login the private key stays with the client. A changed host '
        'key warrants checking the server’s identity before reconnecting.'),
    'apt': (
        'Debian · APT package management',
        'https://manpages.debian.org/trixie/apt/apt.8.en.html',
        'apt update refreshes package information from configured repositories. '
        'apt upgrade installs available updates and can add dependencies. It skips '
        'upgrades that would remove installed packages. apt full-upgrade can remove '
        'packages, so review the proposed changes before accepting.'),
    'venv': (
        'Python · Virtual environments',
        'https://docs.python.org/3/library/venv.html',
        'python -m venv ENV creates a project environment using the selected Python. '
        'By default it has its own installed packages. Activation puts its executable '
        'directory first on PATH in that shell. Calling the environment’s interpreter '
        'directly also works without activation.'),
    'revert': (
        'Git · Reverting commits',
        'https://git-scm.com/docs/git-revert',
        'On a clean working tree, git revert normally records a new commit that reverses '
        'an earlier commit’s changes. The original commit stays in history, which is '
        'useful on shared branches. Conflicting changes may need manual resolution.'),
    'restore': (
        'Git · Restoring and unstaging files',
        'https://git-scm.com/docs/git-restore',
        'git restore --staged updates the index from HEAD by default and leaves the '
        'working file alone. Plain git restore replaces the working file with its indexed '
        'version by default and can discard local edits. Check which changes you want to keep.'),
    'docker': (
        'Docker · Port publishing and mapping',
        'https://docs.docker.com/engine/network/port-publishing/',
        'For a typical bridge network, -p HOST_PORT:CONTAINER_PORT publishes a container '
        'port on the host. Omitting the host IP can expose it on external interfaces. '
        'For IPv4 loopback use -p 127.0.0.1:8080:80. Docker versions before 28.0.0 '
        'could allow same-network peers to reach ports published to localhost.'),
    'systemd': (
        'Debian · Managing units with systemctl',
        'https://manpages.debian.org/trixie/systemd/systemctl.1.en.html',
        'systemctl start starts a unit now. enable sets up its configured activation '
        'links, often for boot or login. enable --now does both. Use --user for your '
        'user manager. After editing a unit file, daemon-reload rereads unit definitions. '
        'A running service may still need a restart.'),
    'journal': (
        'Debian · Reading service logs with journalctl',
        'https://manpages.debian.org/trixie/systemd/journalctl.1.en.html',
        'journalctl -u UNIT selects entries for a system unit. Use journalctl --user '
        '-u UNIT for your user service when persistent journal storage is available. '
        'Add -b to focus on the current boot.'),
}


def _words(text):
    # Treat hyphens, nonbreaking dashes and punctuation alike. Bound work on pasted files.
    return ' '.join(re.findall(r'[\w]+', unicodedata.normalize('NFKC', (text or '')[:4096]).casefold()))


def _topic(q):
    def has(pattern):
        return bool(re.search(r'\b(?:' + pattern + r')\b', q))

    if has(r'wol|wake ?on ?lan|etherwake|magic packets?|upsnap') or (
        has(r'wake|waking|wakes') and has(r'remotely|remote|tailscale|tailnet|over (?:the )?internet|from (?:outside|away)') and
        has(r'pc|desktop|computer|laptop|machine|server|nas|device|it|wake (?:up )?remotely')
    ):
        return 'wol'
    if has(r'apt get|apt (?:update|upgrade|install|full upgrade|remove|purge|packages?|repositories|cache|search|commands?|package manager)') or (
        has('apt') and has(r'debian|ubuntu|package manager|packages|repositories')
    ):
        return 'apt'
    if has(r'venv|virtualenv|python\d* (?:\w+ ){0,2}virtual environments?') or (
        has(r'virtual environments?') and has(r'python\d*|pip')
    ):
        return 'venv'
    if has(r'git') and has(r'undo|revert\w*|unstag\w*|restore|reset|discard|back out|roll back|rollback'):
        return 'git'
    if has(r'docker|dockerfile') and has(r'ports?|expos\w*|publish\w*|docker run p|localhost|loopback'):
        return 'docker'
    if has(r'systemd|systemctl|journalctl') or (
        has(r'linux|debian|ubuntu') and has(r'services?|daemon') and
        has(r'start|stop|enable|disable|restart|logs?|boot|login|status|failed')
    ):
        return 'systemd'
    tail = has(r'tailscale|tailnet')
    ssh = has(r'ssh|openssh|sshd')
    if ssh and tail:
        return 'tssh'
    if (tail or ssh) and (
        len(q.split()) <= 3 or
        has(r'(?:what (?:is|does)|explain|how (?:does|do)|using|use|over|via|with|need|require|run|join|on) (?:a |the )?(?:tailscale|tailnet|ssh|openssh|sshd)') or
        has(r'connect\w*|tunnel\w*|authenticat\w*|host keys?|public keys?|fingerprints?|remote access|private network|'
            r'vpn|wireguard|peers?|access rules?|port forwarding|login|log in|encrypted|encryption|relay|subnet|magicdns')
    ):
        return 'tailscale' if tail else 'ssh'
    return ''


def select_sources(question, previous_user=''):
    """Return up to three independent source records. Only a follow-up borrows context."""
    q = _words(question)
    if not q or re.match(r'^(?:translate|rewrite|proofread|summarize this text|write (?:a |an )?(?:poem|story|joke))\b', q):
        return []
    topic = _topic(q)
    # A follow-up may refer to a participant in an earlier wake setup by role.
    if len(q) <= 360 and re.search(
        r'\b(?:the (?:pc|desktop|computer|target|helper|relay|pi)|(?:a |the )?raspberry pi|it)\b', q
    ) and re.search(r'\b(?:tailscale|tailnet)\b', q) and re.search(
        r'\b(?:have to|need|join|run|install|with|on the tailnet)\b', q
    ) and _topic(_words(previous_user)) == 'wol' and topic in ('', 'tssh', 'tailscale'):
        topic = 'wol'
    if len(q) <= 360 and re.search(
        r'\b(?:this|that|it|these|those|instead|same (?:thing|setup)|the (?:pi|relay|helper|packet)|'
        r'what about|how about|and (?:with|over|on|if)|explain (?:more|further)|tell me more)\b', q
    ):
        previous = _topic(_words(previous_user))
        if previous == 'wol' and topic in ('tailscale', 'tssh', 'ssh') and re.search(
            r'\b(?:work|works|wake|waking|using|over|with|via|need|require|the pi|the relay|what about|how about)\b', q
        ):
            topic = 'wol'
        elif not topic and re.search(
            r'\b(?:(?:this|that|it|these|those|the (?:pi|relay|helper|packet)) '
            r'(?:work|works|do|does|mean|help|require|need|safe|secure|necessary|possible|happen|fail|enabled|configured)\b|'
            r'(?:why is|explain|set up|use|test|verify|disable|enable|configure|install|check) (?:it|this|that)(?: again| further| in detail| step by step)?$|'
            r'what about the (?:pi|relay|helper|packet)|tell me more$|explain (?:more|further)$)', q
        ):
            topic = previous

    if topic == 'wol':
        keys = ('relay', 'wake', 'magic')
    elif topic == 'git':
        keys = ('restore', 'revert') if re.search(r'\b(?:unstag\w*|restore|staged|discard|file)\b', q) else ('revert', 'restore')
    elif topic == 'systemd':
        keys = ('journal', 'systemd') if re.search(r'\b(?:journalctl|logs?|journal)\b', q) else ('systemd', 'journal')
    elif topic == 'tssh':
        keys = ('tssh', 'ssh', 'tailscale')
    else:
        keys = (topic,) if topic else ()
    return [dict(title=title, url=url, text=text, kind='offline')
            for title, url, text in (_REFS[key] for key in keys)]

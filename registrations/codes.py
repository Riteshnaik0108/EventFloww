"""Human-friendly unique codes (no database or Django needed, so they are easy to test)."""
import re
import secrets

# No 0/O, 1/I/L: codes are easy to read aloud and type at a check-in desk.
ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'

REGISTRATION_ID_RE = re.compile(rf'^EF-[{ALPHABET}]{{4}}-[{ALPHABET}]{{4}}$')


def generate_code(prefix, groups=2, size=4):
    """e.g. generate_code('EF') -> 'EF-7K3M-Q9TA'  (32**8 ≈ 1.1 trillion combinations)."""
    parts = [''.join(secrets.choice(ALPHABET) for _ in range(size)) for _ in range(groups)]
    return f'{prefix}-' + '-'.join(parts)


def normalise_registration_id(text):
    """Accepts 'ef-7k3m-q9ta', 'EF7KMQ9TA' etc. and returns 'EF-7K3M-Q9TA' (or '' if not valid)."""
    compact = re.sub(r'[\s-]', '', (text or '').upper())
    if len(compact) == 10 and compact.startswith('EF'):
        candidate = f'EF-{compact[2:6]}-{compact[6:10]}'
        if REGISTRATION_ID_RE.match(candidate):
            return candidate
    return ''

"""Point every media link in data/**/*.json at our own media host.

The scraped JSON links images and audio to https://assets.conduire.ma/...
The same files are in this repo under files/ and are deployed (without
files/audio, an unused duplicate) to Cloudflare Pages from the folder
"2 - app data/cloudflare_media". Each link becomes

    <base-url>/quizzes/...      (was quizzes/...)
    <base-url>/panneaux/...     (was signs/...)
    <base-url>/situations/...   (was mawaqif/images/...)

Usage (from the repo root):
    python scripts/rehost-media-links.py https://codesiya9ati-media.pages.dev           # dry run
    python scripts/rehost-media-links.py https://codesiya9ati-media.pages.dev --write   # rewrite
    python scripts/rehost-media-links.py <base-url> --list > urls.txt                   # new URLs

Nothing is written unless every link has a matching file under files/.
The JSON text is edited in place (no re-serialisation), so formatting and
key order stay exactly as they were.
"""
import os
import re
import sys

OLD_HOST = 'https://assets.conduire.ma/'

# conduire.ma path prefix -> path on the media host (= path under files/)
PREFIXES = [
    ('quizzes/', 'quizzes/'),
    ('signs/', 'panneaux/'),
    ('mawaqif/images/', 'situations/'),
]

URL_RE = re.compile(re.escape(OLD_HOST) + r'[^"\s]+')


def map_path(path):
    for old, new in PREFIXES:
        if path.startswith(old):
            return new + path[len(old):]
    return None


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    write = '--write' in sys.argv
    list_only = '--list' in sys.argv
    if len(args) != 1 or not re.fullmatch(r'https://[\w.-]+(/[\w./-]*)?', args[0]):
        sys.exit('usage: rehost-media-links.py <https-base-url> [--write | --list]')
    base = args[0].rstrip('/') + '/'
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    problems, changed, new_urls = [], {}, set()
    total = 0
    for dp, _, fs in os.walk(os.path.join(root, 'data')):
        for f in sorted(fs):
            if not f.endswith('.json'):
                continue
            p = os.path.join(dp, f)
            with open(p, encoding='utf-8', newline='') as fh:
                text = fh.read()

            def repl(m):
                path = m.group(0)[len(OLD_HOST):]
                public = map_path(path)
                if public is None:
                    problems.append(f'no mapping: {m.group(0)}')
                    return m.group(0)
                if not os.path.isfile(os.path.join(root, 'files', public)):
                    problems.append(f'missing file: files/{public}')
                new_urls.add(base + public)
                return base + public

            new_text, n = URL_RE.subn(repl, text)
            if n:
                total += n
                changed[p] = (new_text, n)

    if list_only:
        print('\n'.join(sorted(new_urls)))
        return
    print(f'{total} links ({len(new_urls)} unique) in {len(changed)} files')

    if problems:
        print(f'\n{len(problems)} problem(s), nothing written:')
        for pr in problems[:20]:
            print('  ' + pr)
        sys.exit(1)
    if not write:
        print('Dry run: add --write to rewrite the files.')
        return
    for p, (new_text, _) in changed.items():
        with open(p, 'w', encoding='utf-8', newline='') as fh:
            fh.write(new_text)
    print('Written.')


if __name__ == '__main__':
    main()

"""Structural stage gate; validates evidence references, not their authenticity or authority."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'specs'
AC = re.compile(r'^- ((?:TA-\d{3}|LC)-AC\d{2}):', re.M)
TASK = re.compile(r'^- \[([ xX])\] (\S+)', re.M)
ROW = re.compile(r'^\| ([^|]+?) \| \[(\d{3})\]\(([^/]+)/spec\.md\) \| ([^|]+?) \|', re.M)
PACKAGE = re.compile(r'\d{3}-[a-z0-9-]+')


def validate_package(spec, tasks, state, acceptance=None):
    criteria = AC.findall(spec)
    checks = TASK.findall(tasks)
    errors = []
    if not criteria or len(set(criteria)) != len(criteria):
        errors.append('invalid criterion IDs')
    if any(not re.search(r'\b' + re.escape(a) + r'\b', tasks) for a in criteria):
        errors.append('missing criterion task')
    if not checks or len({t for _, t in checks}) != len(checks):
        errors.append('invalid task IDs')
    if state == 'closed':
        if any(x.lower() != 'x' for x, _ in checks):
            errors.append('open task at closure')
        data = acceptance if isinstance(acceptance, dict) else {}
        if data.get('decision') != 'PASS' or not data.get('review_ref') or not data.get('next_need'):
            errors.append('missing closure decision/review/next need')
        rows = data.get('criteria', [])
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            return errors + ['invalid receipt list']
        ids = [r.get('criterion') for r in rows]
        if sorted(str(x) for x in ids) != sorted(criteria):
            errors.append('missing/duplicate/foreign acceptance criterion')
        for r in rows:
            if (r.get('result') != 'PASS' or not re.fullmatch(r'[0-9a-f]{40}', str(r.get('source_commit', '')))
                    or not re.fullmatch(r'[0-9a-f]{64}', str(r.get('artifact_sha256', '')))
                    or not all(r.get(k) for k in ('receipt_ref', 'verifier', 'review_ref'))):
                errors.append('criterion evidence incomplete or not PASS')
    elif state not in {'candidate', 'gated', 'in progress', 'blocked'}:
        errors.append('unknown stage state')
    return errors


def validate_index(index, packages):
    rows = ROW.findall(index)
    errors = []
    dirs = [d for _, _, d, _ in rows]
    if set(dirs) != set(packages) or len(set(dirs)) != len(dirs):
        errors.append('missing, foreign or duplicate stage mapping')
    if any(not PACKAGE.fullmatch(d) or label != d[:3] for _, label, d, _ in rows):
        errors.append('invalid stage identity')
    active_tracks = [track for track, _, _, state in rows if state != 'closed']
    if len(set(active_tracks)) != len(active_tracks):
        errors.append('multiple active stages for track')
    if len({d[:3] for d in dirs}) != len(dirs):
        errors.append('duplicate stage number')
    return rows, errors


def main():
    packages = {p.name for p in ROOT.iterdir() if p.is_dir() and PACKAGE.fullmatch(p.name)}
    rows, errors = validate_index((ROOT / 'STAGES.md').read_text(), packages)
    for _, _, d, state in rows:
        if not PACKAGE.fullmatch(d):
            continue
        p = ROOT / d
        if not all((p / f).is_file() for f in ('spec.md', 'plan.md', 'tasks.md')):
            errors.append(d + ': missing package file')
            continue
        if int(d[:3]) < 3:  # original native criteria have their own pinned checker
            expected = {'001': 'existing in progress', '002': 'existing open'}
            if state != expected[d[:3]]:
                errors.append(d + ': native status change requires native review integration')
            continue
        if state == 'closed' and not (p / 'acceptance.md').is_file():
            errors.append(d + ': missing human-readable acceptance')
        a = p / 'acceptance.json'
        data = json.loads(a.read_text()) if a.is_file() else None
        errors.extend(d + ': ' + e for e in validate_package((p/'spec.md').read_text(), (p/'tasks.md').read_text(), state.strip(), data))
    if errors:
        raise SystemExit('\n'.join(errors))
    print(f'Structural PASS: {len(rows)} stages; actual evidence and authority still require review')


if __name__ == '__main__':
    main()

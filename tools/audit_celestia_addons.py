"""Find conflicting Celestia orbital overrides, without changing any addon.

Run with Python 3 (no packages required):
    python audit_celestia_addons.py
    python audit_celestia_addons.py --extras "D:\\Celestia\\extras" --output report

Reports include readable TDB dates, original Julian dates, body names, source
lines, and both conflicting definitions. --annotated-copies DIRECTORY also
writes copies of SSC files with date comments; originals are never edited.
This is a static catalog audit, not a Celestia runtime/load-order emulator.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta
import html
import json
import math
from pathlib import Path
import re

TOKEN = re.compile(r'\s+|\#[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|[{}\[\]]|[^\s{}\[\]"#]+', re.S)
J2000 = datetime(2000, 1, 1, 12)
ORBIT_KEYS = {'CustomOrbit', 'EllipticalOrbit', 'SampledOrbit', 'SampledTrajectory',
              'ScriptedOrbit', 'SpiceOrbit', 'FixedPosition', 'FixedSphericalPosition'}


@dataclass
class Token:
    value: str
    raw: str
    line: int
    start: int
    end: int
    quoted: bool = False


def tokens(text):
    result = []; line = 1; previous = 0
    for match in TOKEN.finditer(text):
        raw = match.group()
        line += text.count('\n', previous, match.start())
        token_line = line
        line += raw.count('\n'); previous = match.end()
        if raw.isspace() or raw.startswith(('#', '/*')):
            continue
        quoted = raw.startswith('"')
        value = re.sub(r'\\(["\\])', r'\1', raw[1:-1]) if quoted else raw
        result.append(Token(value, raw, token_line, match.start(), match.end(), quoted))
    return result


def closing(items, start):
    stack = []
    for i in range(start, len(items)):
        if items[i].quoted:
            continue
        value = items[i].value
        if value in ('{', '['):
            stack.append('}' if value == '{' else ']')
        elif value in ('}', ']'):
            if not stack or stack.pop() != value:
                raise ValueError(f'Unbalanced brackets at line {items[i].line}')
            if not stack:
                return i
    raise ValueError(f'Unclosed block at line {items[start].line}')


def properties(items):
    """Read direct properties only; nested Epoch/Ending values stay nested."""
    result = {}; i = 0
    while i < len(items):
        key = items[i].value; i += 1
        if i >= len(items):
            break
        start = i
        if not items[i].quoted and items[i].value in ('{', '['):
            i = closing(items, i) + 1
        else:
            i += 1
        result[key] = items[start:i]
    return result


def read_text(path):
    data = path.read_bytes()
    for encoding in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    raise ValueError('Could not decode catalog')


def julian(value):
    if not value.quoted:
        result = float(value.value)
        if not math.isfinite(result):
            raise ValueError('Nonfinite catalog date')
        return result
    # Celestia uses calendar strings such as "2039 07 11 21:13:43".
    parts = re.findall(r'[-+]?\d+(?:\.\d+)?', value.value.replace('-', ' ').replace('T', ' '))
    if not 1 <= len(parts) <= 6:
        raise ValueError('Unsupported calendar date: ' + value.value)
    numbers = [float(v) for v in parts]
    year = int(numbers[0]); month = int(numbers[1]) if len(numbers) > 1 else 1
    day = int(numbers[2]) if len(numbers) > 2 else 1
    date = datetime(year, month, day)
    seconds = (numbers[3] * 3600 if len(numbers) > 3 else 0) + (numbers[4] * 60 if len(numbers) > 4 else 0) + (numbers[5] if len(numbers) > 5 else 0)
    return 2451545. + ((date - J2000).total_seconds() + seconds) / 86400


def readable(value):
    if value is None:
        return 'unbounded'
    if not math.isfinite(value):
        return 'unbounded past' if value < 0 else 'unbounded future'
    try:
        # Round to nearest second, rather than displaying 20:59:59.99999 as 20:59:59.
        date = J2000 + timedelta(seconds=round((value - 2451545.) * 86400))
        return date.strftime('%Y-%m-%d %H:%M:%S') + ' TDB'
    except (OverflowError, ValueError):
        return f'JD {value:.9f} TDB (outside Python calendar range)'


def signature(props, inherited_frame=(), source_directory=''):
    keys = [k for k in props if k in ORBIT_KEYS]
    if not keys:
        return None
    # A custom orbit controls its own frame; an analytical/sample orbit needs it.
    frame = () if 'CustomOrbit' in props else tuple(t.raw for t in props.get('OrbitFrame', inherited_frame))
    # Two unrelated addons can both name a different file "trajectory.xyzv".
    sampled_scope=source_directory if any(k!='CustomOrbit' and k!='EllipticalOrbit' and k not in ('FixedPosition','FixedSphericalPosition') for k in keys) else ''
    return json.dumps([sorted((k, [t.raw for t in props[k]]) for k in keys), frame, sampled_scope], separators=(',', ':'))


def definitions(path, relative):
    text, encoding = read_text(path); items = tokens(text); i = 0; result = []; problems = []
    while i < len(items):
        begin = i; action = 'Add'
        if items[i].value in ('Add', 'Modify', 'Replace') and not items[i].quoted:
            action = items[i].value; i += 1
        if i + 2 >= len(items) or not items[i].quoted or not items[i+1].quoted or items[i+2].value != '{':
            i = begin + 1
            if not items[begin].quoted and items[begin].value in ('{', '['):
                i = closing(items, begin) + 1
            continue
        names, parent = [name for name in items[i].value.split(':') if name], items[i+1].value
        end = closing(items, i+2); props = properties(items[i+3:end]); i = end + 1
        # Unnamed mesh pieces are independent objects, not a shared named body.
        if not names:
            continue
        row = dict(body=names[0], aliases=names, parent=parent, action=action, file=relative.as_posix(),
                   addon=relative.parts[0] if len(relative.parts) > 1 else '(extras root)',
                   line=items[begin].line, encoding=encoding, phases=[])
        try:
            beginning = julian(props['Beginning'][0]) if 'Beginning' in props else -math.inf
            ending = julian(props['Ending'][0]) if 'Ending' in props else math.inf
            frame = props.get('OrbitFrame', ())
            if 'Timeline' in props:
                phases = props['Timeline'][1:-1]; k = 0; previous = beginning
                while k < len(phases):
                    if phases[k].value != '{' or phases[k].quoted:
                        k += 1; continue
                    stop = closing(phases, k); phase = properties(phases[k+1:stop]); k = stop + 1
                    start = julian(phase['Beginning'][0]) if 'Beginning' in phase else previous
                    finish = julian(phase['Ending'][0]) if 'Ending' in phase else ending
                    if finish <= start:
                        raise ValueError('Timeline phase has non-increasing dates')
                    sig = signature(phase, frame, relative.parent.as_posix())
                    if sig:
                        row['phases'].append(dict(start=max(start, beginning), end=min(finish, ending), signature=sig,
                                                  orbit_types=sorted(ORBIT_KEYS.intersection(phase))))
                    previous = finish
            else:
                sig = signature(props, source_directory=relative.parent.as_posix())
                if sig:
                    row['phases'].append(dict(start=beginning, end=ending, signature=sig,
                                              orbit_types=sorted(ORBIT_KEYS.intersection(props))))
            if row['phases']:
                result.append(row)
        except (ValueError, OverflowError, IndexError) as error:
            problems.append(dict(file=relative.as_posix(), line=row['line'], error=str(error)))
    return result, problems, text


def conflicts(rows):
    result = []
    for i, left in enumerate(rows):
        for right in rows[i+1:]:
            if left['parent'].casefold() != right['parent'].casefold():
                continue
            if not {v.casefold() for v in left['aliases']}.intersection(v.casefold() for v in right['aliases']):
                continue
            windows = []
            for a in left['phases']:
                for b in right['phases']:
                    start, end = max(a['start'], b['start']), min(a['end'], b['end'])
                    if start < end and a['signature'] != b['signature']:
                        windows.append(dict(start_jd=start, end_jd=end, first_orbit=a['orbit_types'], second_orbit=b['orbit_types']))
            if windows:
                result.append(dict(body=left['body'], parent=left['parent'], first_file=left['file'], first_line=left['line'],
                                   second_file=right['file'], second_line=right['line'], first_addon=left['addon'], second_addon=right['addon'], windows=windows))
    return result


def clean_json(value):
    if isinstance(value, dict):
        return {k: clean_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean_json(v) for v in value]
    return None if isinstance(value, float) and not math.isfinite(value) else value


def annotate(text):
    edits = []
    items = tokens(text)
    for i, item in enumerate(items[:-1]):
        if item.quoted or item.value not in ('Epoch', 'Beginning', 'Ending'):
            continue
        value = items[i+1]
        if value.quoted:
            continue
        try:
            date = readable(julian(value))
        except ValueError:
            continue
        # Put the comment *before* the property: inline comments would swallow
        # a closing brace or another property on the same original line.
        edits.append((item.start, f'\n# {item.value}: {date}\n'))
    for start, addition in reversed(edits):
        text = text[:start] + addition + text[start:]
    return text


def catalog_dates(text):
    items=tokens(text);result=[]
    for i,item in enumerate(items[:-1]):
        if item.quoted or item.value not in ('Epoch','Beginning','Ending'):
            continue
        try:value=julian(items[i+1])
        except (ValueError,OverflowError):continue
        result.append(dict(line=item.line,property=item.value,original=items[i+1].raw,julian_date_tdb=value,date_tdb=readable(value)))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--extras', type=Path, default=Path('C:/Program Files/Celestia/extras'))
    parser.add_argument('--output', type=Path, default=Path('celestia-addon-audit'))
    parser.add_argument('--annotated-copies', type=Path)
    args = parser.parse_args(argv)
    extras = args.extras.resolve()
    if not extras.is_dir():
        parser.error('Extras directory not found: ' + str(extras))
    output = args.output.resolve()
    if output == extras or extras in output.parents:
        parser.error('Write reports outside extras so Celestia cannot load the report copies.')
    copies = args.annotated_copies.resolve() if args.annotated_copies else None
    if copies and (copies == extras or extras in copies.parents or copies in extras.parents):
        parser.error('Annotated copies must be outside extras; never overwrite the installed catalogs.')
    output.mkdir(parents=True, exist_ok=True); rows = []; errors = []; dates = []; files = sorted(p for p in extras.rglob('*') if p.is_file() and p.suffix.casefold() == '.ssc')
    for path in files:
        relative = path.relative_to(extras)
        try:
            found, problems, text = definitions(path, relative); rows.extend(found); errors.extend(problems)
            dates.extend(dict(file=relative.as_posix(),**row) for row in catalog_dates(text))
            if copies:
                dest = copies / relative; dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(annotate(text), encoding='utf-8')
        except (OSError, ValueError) as error:
            errors.append(dict(file=relative.as_posix(), error=str(error)))
    overlaps = conflicts(rows)
    for row in rows:
        for phase in row['phases']:
            phase.update(start_date_tdb=readable(phase['start']), end_date_tdb=readable(phase['end']))
            phase.pop('signature')
    lines = [f'Celestia addon orbit audit: {len(files)} SSC files, {len(rows)} orbital definitions, {len(overlaps)} conflicting pairs.',
             'Dates are TDB, not local civil time. Original files were not modified.',
             'These are potential conflicts. Actual load order determines which definition Celestia uses.',
             'Identical orbit definitions are ignored. Stock fallback phases can still overwrite another addon\'s JPL patch.', '']
    for item in overlaps:
        lines += [f"{item['parent']}/{item['body']}", f"  {item['first_file']}:{item['first_line']}", f"  {item['second_file']}:{item['second_line']}"]
        for window in item['windows']:
            window.update(start_date_tdb=readable(window['start_jd']), end_date_tdb=readable(window['end_jd']))
            lines.append(f"    {window['start_date_tdb']} -> {window['end_date_tdb']}  |  {','.join(window['first_orbit'])} vs {','.join(window['second_orbit'])}")
        lines.append('')
    if errors:
        lines += ['FILES/BLOCKS REQUIRING REVIEW'] + [str(row) for row in errors] + ['']
    lines += ['ALL CATALOG DATES (including Keplerian Epoch values)']
    for row in dates:
        lines.append(f"{row['file']}:{row['line']} | {row['property']} {row['original']} = {row['date_tdb']}")
    lines += ['', 'ALL ORBITAL COVERAGE (converted dates)']
    for row in rows:
        lines.append(f"{row['parent']}/{row['body']} | {row['file']}:{row['line']}")
        for phase in row['phases']:
            lines.append(f"  {phase['start_date_tdb']} -> {phase['end_date_tdb']} | {','.join(phase['orbit_types'])}")
    report='\n'.join(lines)+'\n'
    (output/'overlaps.txt').write_text(report, encoding='utf-8')
    document=dict(scanned_files=len(files),definitions=rows,conflicts=overlaps,dates=dates,errors=errors,
                  note='Static potential orbital conflicts; runtime load order is not inferred. Dates are TDB.')
    (output/'overlaps.json').write_text(json.dumps(clean_json(document),indent=2,ensure_ascii=False),encoding='utf-8')
    markup='<!doctype html><meta charset="utf-8"><title>Celestia addon audit</title><style>body{background:#181818;color:#ddd;font:15px system-ui;margin:2em}pre{white-space:pre-wrap;line-height:1.6}input{width:90%;padding:12px}h1{color:#faaf65}</style><h1>Celestia addon orbit audit</h1><p>Use Ctrl+F to find Ganymede, Callisto, or an addon name.</p><pre>'+html.escape(report)+'</pre>'
    (output/'overlaps.html').write_text(markup,encoding='utf-8')
    print(lines[0])
    for item in overlaps[:20]:
        print(f"  {item['body']}: {item['first_addon']} <-> {item['second_addon']} ({len(item['windows'])} overlapping ranges)")
    print('Readable report:',output/'overlaps.html')
    print('Text report:',output/'overlaps.txt')
    print('JSON report:',output/'overlaps.json')
    if errors:print(f'{len(errors)} files/blocks could not be fully interpreted; see report.')
    return document


if __name__ == '__main__':
    main()

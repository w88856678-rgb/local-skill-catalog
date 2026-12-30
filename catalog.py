#!/usr/bin/env python3
"""Generate a local, names-only skill index from an explicit set of roots."""
import argparse
import errno
import stat
import html
import json
import os
import tempfile
import unicodedata
from pathlib import Path
import re
import sys
from collections import Counter
from functools import lru_cache


def read_name(stream):
    """Read only a bounded UTF-8 header. Never fall through into the skill body."""
    budget = 16384
    name = None
    first = True
    while budget:
        line = stream.readline(budget + 1)
        if not line or len(line) > budget:
            return None
        budget -= len(line)
        try:
            text = line.decode('utf-8-sig' if first else 'utf-8').rstrip('\r\n')
        except UnicodeDecodeError:
            return None
        if first:
            first = False
            if text.rstrip() != '---':
                return None
            continue
        # A document end or the next document start also ends the header.
        # Never search a later paragraph for a missing name.
        if re.match(r'^(?:---|\.\.\.)(?:\s|$)', text):
            tail = text[3:].lstrip()
            return name if not tail or tail.startswith('#') else None
        field = re.fullmatch(r"""(?:name|'name'|"name")[ \t]*:(.*)""", text)
        if field:
            if name is not None:
                return None
            # The simple name grammar excludes '#', including inside quotes.
            value = re.split(r'[ \t]#', field[1], maxsplit=1)[0].strip()
            if len(value) >= 2 and value[0] in "'\"" and value[-1] == value[0]:
                value = value[1:-1].strip()
            # Validate canonical characters while retaining the original spelling.
            canonical = unicodedata.normalize("NFC", value)
            # Hangul fillers are word characters but can form an empty-looking title.
            visible = canonical.strip(" \u115f\u1160\u3164\uffa0")
            if not re.fullmatch(r'[\w. -]{1,100}', canonical) or visible in ('', '.', '..'):
                return None
            name = value
    return None


def inspect_skill(path):
    with path.open('rb') as stream:
        return read_name(stream)


SKIP_LABELS = {
    'outside_roots': '超出指定目录',
    'unresolved_link': '链接失效或循环',
    'invalid_header': '名称或文件头无效',
    'unreadable': '文件不可读或类型不支持',
}


def scan(roots, *, within_roots=False):
    seen = set()
    names = Counter()
    skipped = dict.fromkeys(SKIP_LABELS, 0)
    allowed = {Path(root).resolve(strict=True) for root in roots}

    def outside(target):
        return within_roots and target not in allowed and not any(r in target.parents for r in allowed)

    for root in sorted(allowed):
        for folder in sorted(root.iterdir()):
            if folder.name.startswith('.'):
                continue
            try:
                # Check a directory link before looking for a file under its target.
                if folder.is_symlink():
                    folder = folder.resolve(strict=True)
                    if outside(folder):
                        skipped['outside_roots'] += 1
                        continue
                    if not folder.is_dir():
                        skipped['unreadable'] += 1
                        continue
                candidate = folder / 'SKILL.md'
                try:
                    candidate.lstat()
                except (FileNotFoundError, NotADirectoryError):
                    continue  # Ordinary non-skill directories and files.
                path = candidate.resolve(strict=True)
                if outside(path):
                    skipped['outside_roots'] += 1
                    continue
                info = path.stat()
                if not stat.S_ISREG(info.st_mode):
                    skipped['unreadable'] += 1
                    continue
                ident = (info.st_dev, info.st_ino)
                if ident in seen:
                    continue
                seen.add(ident)
                name = inspect_skill(path)
                if name is None:
                    skipped['invalid_header'] += 1
                else:
                    names[name] += 1
            except RuntimeError:
                # Python versions before 3.13 report a link cycle as RuntimeError.
                skipped['unresolved_link'] += 1
            except OSError as error:
                if error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                    skipped['unresolved_link'] += 1
                else:
                    skipped['unreadable'] += 1
    return names, skipped


def inventory(roots, *, within_roots=False):
    names, skipped = scan(roots, within_roots=within_roots)
    return names, sum(skipped.values())


def counts(names, missing, *, strict=False):
    result = {
        'unique_names':len(names),
        'definitions':sum(names.values()),
        'repeated_names':sum(1 for n in names.values() if n>1),
        'skipped':missing,
    }
    if strict:
        # Count distinct spellings, not duplicate files or pairs in the same group.
        variants = Counter(collision_key(name) for name in names)
        result['similar_name_groups'] = sum(n > 1 for n in variants.values())
    return result


def collision_key(name):
    return ' '.join(unicodedata.normalize('NFKC', name).casefold().split())


@lru_cache(maxsize=1)
def fold_exceptions():
    """Small, name-independent table for case folding in the offline search page."""
    # JS has lowercase but no full casefold. Only ship the exceptional characters.
    pairs = {c: c.casefold() for c in map(chr, range(sys.maxunicode + 1))
             if c.lower() != c.casefold()}
    return json.dumps(pairs, ensure_ascii=True, separators=(',', ':')).replace('<', r'\u003c')


def page(names, missing, reasons=None):
    summary = ''
    if reasons and missing:
        breakdown = ''.join(f'<span>{label} {int(reasons[key])} 项</span>'
                            for key, label in SKIP_LABELS.items() if reasons[key])
        summary = '<section id="skips" aria-label="跳过原因">' + breakdown + '</section>'

    totals = Counter()
    for name, n in names.items():
        totals[collision_key(name)] += n
    rows = []
    for name, n in sorted(names.items(), key=lambda p: (collision_key(p[0]), p[0])):
        similar = totals[collision_key(name)] - n
        warnings = []
        if n > 1:
            warnings.append(f"{n} 份同名定义")
        if similar:
            warnings.append(f"另有 {similar} 份写法相近")
        repeated = 'yes' if warnings else 'no'
        rows.append(f'<li data-repeat="{repeated}"><span>{html.escape(name)}</span><b>' +
                    '，'.join(warnings) + '</b></li>')
    items = ''.join(rows)
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>本机技能索引</title><style>
body{font:16px/1.7 system-ui;max-width:760px;margin:6vh auto;padding:0 24px;color:#162946;background:#f6f8fb}
h1{letter-spacing:-1px}p{color:#4a5d77}input{font:inherit;padding:10px 12px;width:100%;box-sizing:border-box;border:1px solid #8697ae;border-radius:6px}
li{padding:12px 4px;display:flex;justify-content:space-between;gap:12px;border-bottom:1px solid #d3dfed;overflow-wrap:anywhere}
li>span{min-width:0;white-space:break-spaces}
li[hidden]{display:none}button{font:inherit;padding:2px 10px;margin:10px;background:white;border:1px solid #8697ae;border-radius:6px;cursor:pointer}b{color:#9d4711;font-weight:500;font-size:14px;text-align:right;max-width:50%}ul{padding:0}
#skips{display:grid;gap:4px 18px;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));padding:12px 16px;border-left:3px solid #b77326;background:#fff6e9;color:#70471c;font-size:14px}
#skips + #filters{margin-top:16px}
</style><main><h1>本机技能索引</h1><p>''' + f'{len(names)} 个名称，跳过 {missing} 项。' + '''
未收录正文和文件路径。请勿分享真实索引。</p>''' + summary + '''
<div id="filters">
<input type="search" id="q" aria-label="筛选名称" placeholder="搜索技能名称" autocomplete="off" spellcheck="false">
<label><input style="width:auto" type="checkbox" id="repeat"> 只看重复或相近名称</label>
<button id="reset" type="button">清除筛选</button></div><p id="total" role="status"></p><ul>''' + items + '''</ul></main><script>
const filters=document.getElementById('filters');
let q=document.querySelector('#q');
const lines=[...document.querySelectorAll('li')];
const repeat=document.querySelector('#repeat');
const folds=''' + fold_exceptions() + ''';
const normalize=value=>Array.from(value.normalize('NFKC'),c=>folds[c] ?? c.toLowerCase()).join('').trim().replace(/\\s+/g,' ');
const catalog=lines.map(item=>[item,normalize(item.querySelector('span').textContent)]);
filters.hidden=!lines.length;
const emptyNote=document.getElementById('skips') ?
  '未收录可用名称。请对照跳过原因检查链接、文件权限和名称格式，再重新生成。' :
  '未收录可用名称。请检查每个子目录是否含 SKILL.md 和有效的 name 字段。';
function refresh(){
 const parts=[...new Set(normalize(q.value).split(' ').filter(Boolean))];
 let found=0,excluded=0;
 for(const [item,name] of catalog){
  const match=parts.every(part=>name.includes(part));
  item.hidden=!match || (repeat.checked && item.dataset.repeat!=='yes');
  if(!item.hidden)found++;
  else if(match)excluded++;
 }
 document.querySelector('#total').textContent=!lines.length?emptyNote:
   found?'匹配 '+found+' 项':repeat.checked&&!parts.length?'当前没有重复或相近名称':
   excluded?'有 '+excluded+' 项符合关键词，取消「只看重复或相近名称」即可查看。':'未找到匹配的名称';
}
function resetFilters(){
 // An empty search box can still have an undo history. Reset the control too.
 const previous=q;
 previous.value='';
 q=previous.cloneNode(false);
 previous.replaceWith(q);
 repeat.checked=false;
 refresh();
 q.focus();
}
repeat.onchange=refresh;
filters.oninput=e=>{if(e.target===q)refresh()};
document.getElementById('reset').onclick=resetFilters;
filters.onkeydown=e=>{
 if(e.key!=='Escape' || e.isComposing || e.keyCode===229)return;
 e.preventDefault();
 resetFilters();
};
refresh();
</script></html>'''


def write_index(path, content):
    """Publish a complete private file without ever replacing an existing one."""
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix='.catalog-')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(content)
        os.link(temporary, path)
    finally:
        os.unlink(temporary)


class CatalogParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's message may contain literal directory names or option values.
        self.print_usage(sys.stderr)
        self.exit(2, '请检查参数。至少提供一个根目录，并选择 --counts-only 或 -o 文件名。用 --help 查看用法。\n')


def main():
    args = CatalogParser(prog='catalog.py', description=__doc__, allow_abbrev=False)
    args.add_argument('roots', nargs='+', help='trusted directories containing skill folders')
    mode = args.add_mutually_exclusive_group(required=True)
    mode.add_argument('--counts-only', action='store_true', help='print anonymous counts only, no HTML')
    mode.add_argument('-o', '--output', type=Path, action='append', help='one new .html output file')
    args.add_argument('--within-roots', action='store_true', help='skip links outside the named directories')
    args.add_argument('--explain-skips', action='store_true',
                      help='include anonymous totals by skip reason in the selected output')
    args.add_argument('--strict', action='store_true',
                      help='exit 3 when entries are missing, unreadable or ambiguous')
    argv = sys.argv[1:]
    if '--' in argv:
        # Some argparse versions consume the separator during the first pass.
        first = argv.index('--') + 1
        argv[first:] = [os.path.join('.', name) if name.startswith('-') else name
                        for name in argv[first:]]
    opts = args.parse_intermixed_args(argv)
    # Path('') means the working directory. An unset variable must not silently
    # widen the scan, including when another explicit root was supplied.
    if any(root == '' for root in opts.roots):
        args.exit(2, '根目录不能为空。要扫描当前目录，请明确指定 . 或其完整路径。\n')
    if opts.output and len(opts.output) != 1:
        args.exit(2, '请只指定一个输出文件。\n')
    output = opts.output[0] if opts.output else None
    if output and output.suffix.lower() != '.html':
        args.exit(2, '输出文件名应以 .html 结尾\n')
    try:
        names, reasons = scan(opts.roots, within_roots=opts.within_roots)
        missing = sum(reasons.values())
        report = counts(names, missing, strict=opts.strict)
        if opts.explain_skips:
            report['skipped_by_reason'] = reasons
        if opts.counts_only:
            print(json.dumps(report))
        else:
            write_index(output, page(names, missing, report.get('skipped_by_reason')))
    except FileExistsError:
        sys.exit('输出已存在，请指定新文件名。')
    except (OSError, RuntimeError):
        sys.exit('无法读取指定的目录或写入文件，请检查权限。')
    if not opts.counts_only:
        print(f'已收录 {len(names)} 个名称，跳过 {missing} 项。')

    if opts.strict and (missing or not names or report['repeated_names']
                        or report['similar_name_groups']):
        sys.exit(3)


if __name__ == '__main__':
    main()

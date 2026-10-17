import json, random, sys, pathlib, shutil
S = pathlib.Path(sys.argv[1]); R = pathlib.Path(sys.argv[2])
def find(rid):
    return next(R.glob(f'outputs/2026-10-1*/*_{rid}'))
NEW = json.loads(sys.argv[3])  # {"E1": ["id1","id2"], ...}
BASE = {'E1': ('rte_ring', ['h7az3u6r','zxnso2zv']), 'E2': ('io_uring', ['2shfts2m','erinejiw']),
 'E3': ('raft', ['2k6s344w','gvnmiz4a']), 'E4': ('stm32_spi', ['ezvqh5zl','kalaf62y']),
 'E5': ('io_uring', ['jlljm3qk','pkt5h43y']), 'E6': ('postgres_wal', ['qmo4m4u7','oggkskwq'])}
topics = {e: (g, b, NEW[e]) for e, (g, b) in BASE.items()}
random.seed(5517)
mapping = {}
out = S/'pw5'; shutil.rmtree(out, ignore_errors=True)
for e,(g,base,after) in topics.items():
    d = out/e; d.mkdir(parents=True)
    shutil.copy(R/'evals/golden'/f'{g}.yaml', d/'golden.yaml')
    ids = [(r,'base') for r in base]+[(r,'after') for r in after]
    random.shuffle(ids)
    mapping[e] = {}
    for i,(rid,kind) in enumerate(ids):
        L = 'ABCDE'[i]
        rd = find(rid)
        t = json.load(open(rd/'trace.json'))
        ctx = t['content'].get('context')
        if isinstance(ctx, list): ctx = '\n\n'.join(map(str, ctx))
        if not ctx and (S/f'{rid}.txt').exists(): ctx = (S/f'{rid}.txt').read_text()
        (d/f'context_{L}.txt').write_text(ctx or '')
        rep = (rd/'report.md').read_text()
        if rep.startswith('---'):
            rep = rep.split('---',2)[2].lstrip()
        (d/f'report_{L}.md').write_text(rep)
        (d/'topic.txt').write_text(t['content'].get('query') or rd.name)
        mapping[e][L] = [rid, kind, len(ctx or ''), len(rep)]
json.dump(mapping, open(S/'pw5_mapping.json','w'), indent=1)
for e,m in mapping.items(): print(e, {k:v[2:] for k,v in m.items()})

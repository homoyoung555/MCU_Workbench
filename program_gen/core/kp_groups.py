"""Compile relay sides from actual PIN DEC traces, never from site parity."""
import re


def compile_kp_groups(frame, site_count):
    sides={};found=False
    for _,row in frame.iterrows():
        match=re.fullmatch(r'\s*\d+F([01])\s*',str(row.get('Trace','')),re.I)
        if not match:continue
        found=True
        raw_site=float(row['Site'])
        if not raw_site.is_integer():raise ValueError('KP.GROUP.SITE_NOT_INTEGER')
        site=int(raw_site)-1;side='F'+match[1]
        if not 0<=site<site_count:raise ValueError('KP.GROUP.SITE_OUT_OF_RANGE')
        if site in sides and sides[site]!=side:raise ValueError('KP.GROUP.CONFLICT: Site '+str(site+1))
        sides[site]=side
    if not found:return ()
    if set(sides)!=set(range(site_count)):raise ValueError('KP.GROUP.INCOMPLETE: every Site needs F0/F1 evidence')
    return tuple((side,tuple(s for s in range(site_count) if sides[s]==side)) for side in ('F0','F1') if side in sides.values())

"""Validation using only one product page; no per-size navigation."""
import re
from urllib.parse import urlsplit

SNAPSHOT_SCRIPT = r'''/* SIZE_SNAPSHOT */
const visible = el => {
  if (!el.getClientRects().length) return false;
  for (let n=el; n; n=n.parentElement) {
    const s=getComputedStyle(n);
    if (n.hidden || s.display==='none' || s.visibility==='hidden') return false;
  }
  return true;
};
// Text and URL come from the SAME anchor in ONE synchronous DOM read.
const links=[...document.querySelectorAll('a[href*="swatchAttr"]')].filter(visible);
const sizes=links.filter(a=>{
  const u=new URL(a.href);
  return u.pathname===location.pathname && u.searchParams.getAll('swatchAttr').join(',')==='size';
});
let scope=sizes[0]?.parentElement;
while (scope && sizes.some(a=>!scope.contains(a))) scope=scope.parentElement;
let state=window.__excelAutofillSizeReadiness;
if (!state || state.scope!==scope || !state.scope?.isConnected) {
  state?.observer?.disconnect();
  state={scope,lastMutation:performance.now()};
  if (scope) {
    state.observer=new MutationObserver(()=>{state.lastMutation=performance.now();});
    state.observer.observe(scope,{subtree:true,childList:true,characterData:true,
      attributes:true,attributeFilter:['href','aria-busy']});
  }
  window.__excelAutofillSizeReadiness=state;
}
return {url:location.href, ready:document.readyState, document_id:performance.timeOrigin,
  quiet_ms:performance.now()-state.lastMutation,
  busy:links.some(a=>a.closest('[aria-busy="true"]') || a.querySelector('[aria-busy="true"]')),
  canonicals:[...document.querySelectorAll('link[rel="canonical"]')].map(x=>x.href),
  links:links.map(a=>({label:a.textContent.trim(),href:a.href}))};
'''


def validate_size_label(label):
    if not re.fullmatch(r'(?:[1-9]\d?(?:\.5)?|XXS|XS|S|M|L|XL|XXL|XXXL|[2-9]XL|Free Size|One Size)',label):
        raise ValueError(f'Ambiguous or unsupported size label: {label!r}.')


def validate_snapshot(snapshot, expected_url, parse_variants, identity):
    if not isinstance(snapshot,dict):raise ValueError('Browser did not provide a size snapshot.')
    actual=snapshot.get('url','')
    if identity(actual)!=identity(expected_url) or urlsplit(actual).path!=urlsplit(expected_url).path:
        raise ValueError('Source page redirected to another FSN/product; mapping rejected.')
    canonicals=snapshot.get('canonicals',[])
    if not canonicals or any(urlsplit(c).scheme not in {'http','https'} or
                             urlsplit(c).hostname not in {'flipkart.com','www.flipkart.com'} or
                             urlsplit(c).path!=urlsplit(expected_url).path for c in canonicals):
        raise ValueError('Missing or conflicting canonical source product.')
    for canonical in canonicals:
        from urllib.parse import parse_qs
        if 'pid' in parse_qs(urlsplit(canonical).query,keep_blank_values=True) and identity(canonical)!=identity(expected_url):
            raise ValueError('Canonical FSN contradicts the source URL.')
    records=snapshot.get('links',[])
    variants=parse_variants([(r['label'],r['href']) for r in records],expected_url)
    if not any(v.fsn==identity(expected_url) for v in variants):
        raise ValueError('Original source FSN is absent from its size group.')
    return variants

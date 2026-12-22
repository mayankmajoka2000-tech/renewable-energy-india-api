# ruff: noqa: E501  (inline HTML/CSS templates)
"""
Browser-facing pages for the API: a landing page at "/" and a dark-themed Swagger UI at /docs.

API clients are unaffected: "/" still returns JSON unless the request comes from a browser
(Accept: text/html). Pass ?format=json to force JSON in a browser.
"""
from __future__ import annotations

import html
import json
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.openapi.docs import get_redoc_html
from fastapi.responses import HTMLResponse
from starlette.middleware.base import BaseHTTPMiddleware

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
         '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&'
         'family=Space+Grotesk:wght@500;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">')


def wants_html(request: Request) -> bool:
    if request.query_params.get("format") == "json":
        return False
    return "text/html" in request.headers.get("accept", "")


class TimingCacheMiddleware(BaseHTTPMiddleware):
    """Adds X-Response-Time and a short public cache on successful GETs (the data is static between deploys)."""

    def __init__(self, app, max_age: int = 300):
        super().__init__(app)
        self.max_age = max_age

    async def dispatch(self, request, call_next):
        t = time.perf_counter()
        resp = await call_next(request)
        resp.headers["X-Response-Time"] = f"{(time.perf_counter() - t) * 1000:.1f}ms"
        if request.method == "GET" and resp.status_code == 200 and "cache-control" not in resp.headers:
            resp.headers["Cache-Control"] = f"public, max-age={self.max_age}"
        return resp


def _endpoints(app: FastAPI, examples: dict[str, str]) -> list[dict]:
    spec = app.openapi()
    tags_order = [t["name"] for t in spec.get("tags", [])]
    out = []
    for path, ops in spec["paths"].items():
        op = ops.get("get")
        if not op or path in ("/", "/docs", "/redoc", "/openapi.json") or op.get("deprecated"):
            continue
        params = [p["name"] for p in op.get("parameters", []) if p.get("in") == "query"]
        out.append({
            "path": path, "tag": (op.get("tags") or ["Other"])[0],
            "summary": op.get("summary") or path,
            "desc": (op.get("description") or "").strip().split("\n\n")[0],
            "params": params, "try": examples.get(path, None if "{" in path else path),
        })
    rank = {t: i for i, t in enumerate(tags_order)}
    out.sort(key=lambda e: (rank.get(e["tag"], 99), e["path"]))
    return out


def landing_page(app: FastAPI, request: Request, *, name: str, tagline: str, icon: str,
                 accent: str, accent2: str, stats: list[tuple[str, str, str]],
                 examples: dict[str, str], links: dict[str, str], sources: list[str],
                 snippet_path: str) -> HTMLResponse:
    base = str(request.base_url).rstrip("/").replace("http://", "https://") \
        if request.headers.get("x-forwarded-proto") == "https" else str(request.base_url).rstrip("/")
    eps = _endpoints(app, examples)
    e = html.escape
    groups: dict[str, list[dict]] = {}
    for ep in eps:
        groups.setdefault(ep["tag"], []).append(ep)

    def card(ep):
        chips = "".join(f'<span class="chip">{e(p)}</span>' for p in ep["params"][:8])
        more = f'<span class="chip">+{len(ep["params"]) - 8}</span>' if len(ep["params"]) > 8 else ""
        btn = (f'<button class="try" data-path="{e(ep["try"])}">▶ Try it</button>' if ep["try"] else "")
        return (f'<div class="ep"><div class="eph"><span class="get">GET</span><code>{e(ep["path"])}</code>{btn}</div>'
                f'<div class="eps">{e(ep["summary"])}</div>'
                + (f'<div class="epd">{e(ep["desc"][:220])}</div>' if ep["desc"] and ep["desc"] != ep["summary"] else "")
                + (f'<div class="chips">{chips}{more}</div>' if chips else "") + "</div>")

    sections = "".join(
        f'<section class="grp"><h3>{e(tag)} <span>{len(items)}</span></h3><div class="eps-grid">'
        + "".join(card(x) for x in items) + "</div></section>" for tag, items in groups.items())
    stat_html = "".join(f'<div class="stat"><div class="sv">{e(v)}</div><div class="sk">{e(k)}</div>'
                        f'<div class="sn">{e(n)}</div></div>' for k, v, n in stats)
    link_btns = "".join(
        f'<a class="btn{" pri" if i == 0 else ""}" href="{e(u)}" target="{"_self" if u.startswith("/") else "_blank"}" '
        f'rel="noopener">{e(k)}</a>' for i, (k, u) in enumerate(links.items()))
    url = base + snippet_path
    snippets = {
        "curl": f"curl -s '{url}'",
        "Python": f"import requests\n\nr = requests.get(\"{url}\")\ndata = r.json()\nprint(data)",
        "JavaScript": f"const res = await fetch(\"{url}\");\nconst data = await res.json();\nconsole.log(data);",
        "R": f"library(jsonlite)\n\ndata <- fromJSON(\"{url}\")\nstr(data)",
    }
    tabs = "".join(f'<button class="tab{" on" if i == 0 else ""}" data-t="{k}">{k}</button>' for i, k in enumerate(snippets))
    src = "".join(f"<li>{e(s)}</li>" for s in sources)

    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{e(name)}</title>
<meta name="description" content="{e(tagline)}">{FONTS}
<style>
:root{{--bg:#0b0d11;--s:#14171d;--s2:#1b1f27;--l:#272c36;--ink:#eef1f5;--ink2:#a9b1bd;--ink3:#737c89;--a:{accent};--a2:{accent2}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14.5px/1.6 Inter,system-ui,sans-serif}}
a{{color:var(--a2)}}code,pre{{font-family:'JetBrains Mono',monospace}}
.hero{{position:relative;overflow:hidden;border-bottom:1px solid var(--l)}}
.hero::before{{content:"";position:absolute;inset:-40% -10% auto auto;width:700px;height:700px;border-radius:50%;
 background:radial-gradient(circle,color-mix(in srgb,var(--a) 22%,transparent),transparent 65%)}}
.hero::after{{content:"";position:absolute;inset:auto auto -50% -10%;width:600px;height:600px;border-radius:50%;
 background:radial-gradient(circle,color-mix(in srgb,var(--a2) 16%,transparent),transparent 65%)}}
.w{{max-width:1180px;margin:0 auto;padding:0 22px;position:relative;z-index:1}}
nav{{display:flex;justify-content:space-between;align-items:center;padding:18px 0}}
.logo{{display:flex;gap:10px;align-items:center;font-weight:700;font-family:'Space Grotesk'}}
.logo i{{width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,var(--a),var(--a2));display:grid;place-items:center;font-style:normal;color:#fff}}
.live{{display:inline-flex;gap:8px;align-items:center;font-size:12.5px;color:var(--ink2);border:1px solid var(--l);padding:5px 11px;border-radius:99px;background:rgba(20,23,29,.7)}}
.live b{{width:8px;height:8px;border-radius:50%;background:#0aac23;box-shadow:0 0 0 3px rgba(10,172,35,.2);animation:p 2s infinite}}
@keyframes p{{50%{{box-shadow:0 0 0 6px rgba(10,172,35,.05)}}}}
h1{{font-family:'Space Grotesk';font-size:clamp(32px,5vw,54px);line-height:1.08;letter-spacing:-.03em;margin:46px 0 14px;max-width:820px}}
h1 em{{font-style:normal;background:linear-gradient(90deg,var(--a),var(--a2));-webkit-background-clip:text;background-clip:text;color:transparent}}
.lead{{color:var(--ink2);font-size:17px;max-width:720px;margin:0 0 26px}}
.btns{{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:40px}}
.btn{{display:inline-flex;align-items:center;gap:6px;padding:10px 16px;border-radius:11px;border:1px solid var(--l);background:var(--s);color:var(--ink);text-decoration:none;font-weight:500;font-size:14px}}
.btn:hover{{border-color:var(--a)}}.btn.pri{{background:linear-gradient(135deg,var(--a),color-mix(in srgb,var(--a) 70%,var(--a2)));border:0;color:#fff}}
.stats{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;padding-bottom:42px}}
.stat{{background:rgba(20,23,29,.75);border:1px solid var(--l);border-radius:14px;padding:16px 18px;backdrop-filter:blur(6px)}}
.sv{{font-family:'Space Grotesk';font-size:28px;font-weight:700;letter-spacing:-.02em}}.sk{{color:var(--ink);font-weight:500;font-size:13px}}.sn{{color:var(--ink3);font-size:12px}}
main .w{{padding-top:36px;padding-bottom:60px}}
h2{{font-family:'Space Grotesk';font-size:24px;margin:0 0 6px;letter-spacing:-.02em}}.h2s{{color:var(--ink2);margin:0 0 20px}}
.quick{{display:grid;grid-template-columns:1.1fr 1fr;gap:16px;margin-bottom:44px}}@media(max-width:900px){{.quick{{grid-template-columns:1fr}}}}
.panel{{background:var(--s);border:1px solid var(--l);border-radius:14px;overflow:hidden;display:flex;flex-direction:column;min-width:0}}
.ph{{display:flex;gap:4px;padding:8px;border-bottom:1px solid var(--l);background:var(--s2);align-items:center}}
.tab{{background:none;border:0;color:var(--ink2);padding:6px 12px;border-radius:8px;cursor:pointer;font:500 13px Inter}}.tab.on{{background:var(--l);color:var(--ink)}}
.copy{{margin-left:auto}}
pre{{margin:0;padding:16px 18px;font-size:13px;color:#d7dce4;overflow:auto;white-space:pre-wrap;word-break:break-all}}
#out{{max-height:420px;min-height:220px}}
.k{{color:#7cb7ff}}.str{{color:#6fd3a8}}.n{{color:#f0b35a}}.b{{color:#ee7fac}}
.grp{{margin-bottom:30px}}.grp h3{{font-size:13px;text-transform:uppercase;letter-spacing:.08em;color:var(--ink3);margin:0 0 12px;font-weight:600}}
.grp h3 span{{background:var(--s2);border:1px solid var(--l);border-radius:99px;padding:1px 8px;margin-left:6px;font-size:11px}}
.eps-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:12px}}
.ep{{background:var(--s);border:1px solid var(--l);border-radius:13px;padding:14px 16px;transition:border-color .15s,transform .15s}}
.ep:hover{{border-color:color-mix(in srgb,var(--a) 55%,var(--l));transform:translateY(-1px)}}
.eph{{display:flex;align-items:center;gap:9px}}.eph code{{font-size:13.5px;font-weight:500;overflow:hidden;text-overflow:ellipsis}}
.get{{font:600 10.5px 'JetBrains Mono';color:#0aac23;background:rgba(10,172,35,.12);border-radius:6px;padding:3px 7px}}
.try{{margin-left:auto;background:var(--s2);border:1px solid var(--l);color:var(--ink);border-radius:8px;padding:4px 10px;font:500 12px Inter;cursor:pointer;white-space:nowrap}}
.try:hover{{border-color:var(--a);color:var(--a)}}
.eps{{margin-top:8px;font-weight:500}}.epd{{color:var(--ink2);font-size:13px;margin-top:2px}}
.chips{{display:flex;flex-wrap:wrap;gap:5px;margin-top:10px}}.chip{{font:12px 'JetBrains Mono';color:var(--ink2);background:var(--s2);border:1px solid var(--l);border-radius:6px;padding:1px 7px}}
.meta{{display:flex;gap:14px;color:var(--ink3);font-size:12px;padding:8px 14px;border-top:1px solid var(--l)}}
.src{{background:var(--s);border:1px solid var(--l);border-radius:14px;padding:18px 22px;color:var(--ink2)}}.src li{{margin:4px 0}}
footer{{border-top:1px solid var(--l);color:var(--ink3);font-size:13px}}footer .w{{display:flex;flex-wrap:wrap;justify-content:space-between;gap:10px;padding:22px}}
</style></head><body>
<div class="hero"><div class="w">
<nav><div class="logo"><i>{icon}</i>{e(name)}</div><span class="live"><b></b>Operational · v{e(app.version)}</span></nav>
<h1>{e(name).replace("API", "<em>API</em>")}</h1>
<p class="lead">{e(tagline)}</p>
<div class="btns">{link_btns}</div>
<div class="stats">{stat_html}</div>
</div></div>
<main><div class="w">
<h2>Quick start</h2><p class="h2s">No sign-up and no API key. Every response is JSON, and every record links back to its public source.</p>
<div class="quick">
 <div class="panel"><div class="ph">{tabs}<button class="try copy" id="copy">Copy</button></div><pre id="code"></pre></div>
 <div class="panel"><div class="ph"><span style="padding:6px 8px;color:var(--ink2);font-size:13px">Live response</span><code id="reqp" style="color:var(--ink3);font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap"></code></div>
 <pre id="out">Click "▶ Try it" on any endpoint below to see a live response here.</pre>
 <div class="meta"><span id="m1"></span><span id="m2"></span><span id="m3"></span></div></div>
</div>
<h2>Endpoints</h2><p class="h2s">{len(eps)} read-only GET endpoints. Full parameters and schemas are in the <a href="/docs">interactive docs</a>.</p>
{sections}
<h2 style="margin-top:20px">Data sources</h2><ul class="src">{src}</ul>
</div></main>
<footer><div class="w"><span>{e(name)} · open data, free to use with attribution</span><span>Built by Mayank Majoka</span></div></footer>
<script>
const S={json.dumps(snippets)};let cur=Object.keys(S)[0];
const code=document.getElementById('code'),out=document.getElementById('out');
function show(){{code.textContent=S[cur]}}show();
document.querySelectorAll('.tab').forEach(t=>t.onclick=()=>{{document.querySelectorAll('.tab').forEach(x=>x.classList.remove('on'));t.classList.add('on');cur=t.dataset.t;show()}});
document.getElementById('copy').onclick=e=>{{navigator.clipboard.writeText(S[cur]);e.target.textContent='Copied ✓';setTimeout(()=>e.target.textContent='Copy',1400)}};
function hl(j){{return j.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/("(\\\\u[a-fA-F0-9]{{4}}|\\\\[^u]|[^\\\\"])*"(\\s*:)?|\\b(true|false|null)\\b|-?\\d+(?:\\.\\d*)?(?:[eE][+\\-]?\\d+)?)/g,m=>{{let c='n';if(/^"/.test(m))c=/:$/.test(m)?'k':'str';else if(/true|false|null/.test(m))c='b';return '<span class="'+c+'">'+m+'</span>'}})}}
document.querySelectorAll('.try[data-path]').forEach(b=>b.onclick=async()=>{{
  const p=b.dataset.path;document.getElementById('reqp').textContent='GET '+p;out.textContent='Loading…';
  const t=performance.now();
  try{{const r=await fetch(p,{{headers:{{Accept:'application/json'}}}});const txt=await r.text();let body=txt;
    try{{body=JSON.stringify(JSON.parse(txt),null,2)}}catch(e){{}}
    const lines=body.split('\\n');out.innerHTML=hl(lines.slice(0,400).join('\\n'))+(lines.length>400?'\\n… ('+(lines.length-400)+' more lines)':'');
    m1.textContent='HTTP '+r.status;m2.textContent=Math.round(performance.now()-t)+' ms';m3.textContent=(txt.length/1024).toFixed(1)+' KB';
    out.scrollTop=0;if(window.innerWidth<900)out.scrollIntoView({{behavior:'smooth',block:'center'}});
  }}catch(e){{out.textContent='Request failed: '+e}}
}});
</script></body></html>"""
    return HTMLResponse(page)


DOCS_CSS = """
body{background:#0b0d11;margin:0;font-family:Inter,system-ui,sans-serif}
.topbar{display:none}
.docbar{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:14px 24px;border-bottom:1px solid #272c36;background:#0b0d11;color:#eef1f5;position:sticky;top:0;z-index:10}
.docbar a{color:#a9b1bd;text-decoration:none;margin-left:16px;font-size:14px}.docbar a:hover{color:#fff}
.docbar b{font-family:'Space Grotesk';font-size:17px}
.swagger-ui{filter:invert(.92) hue-rotate(180deg)}
.swagger-ui .microlight,.swagger-ui img{filter:invert(1) hue-rotate(180deg)}
.swagger-ui .info{margin:30px 0}.swagger-ui .info .title{font-family:'Space Grotesk'}
.swagger-ui .opblock{border-radius:10px;box-shadow:none}
.swagger-ui .opblock .opblock-summary{border-radius:10px}
.swagger-ui .scheme-container{box-shadow:none;background:transparent}
.swagger-ui section.models{border-radius:10px}
"""


def docs_page(app: FastAPI) -> HTMLResponse:
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(app.title)} · Docs</title>{FONTS}
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14/swagger-ui.css">
<style>{DOCS_CSS}</style></head><body>
<div class="docbar"><b>{html.escape(app.title)}</b><span><a href="/">Home</a><a href="/redoc">Reference</a><a href="/openapi.json">OpenAPI JSON</a></span></div>
<div id="swagger-ui"></div>
<script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14/swagger-ui-bundle.js"></script>
<script>SwaggerUIBundle({{url:'/openapi.json',dom_id:'#swagger-ui',deepLinking:true,docExpansion:'list',
defaultModelsExpandDepth:0,displayRequestDuration:true,filter:true,tryItOutEnabled:true,
syntaxHighlight:{{theme:'monokai'}},persistAuthorization:false}});</script></body></html>"""
    return HTMLResponse(page)


def mount_docs(app: FastAPI) -> None:
    """Call on an app created with docs_url=None, redoc_url=None."""

    @app.get("/docs", include_in_schema=False)
    def _docs():
        return docs_page(app)

    @app.get("/redoc", include_in_schema=False)
    def _redoc():
        return get_redoc_html(openapi_url="/openapi.json", title=app.title + " · Reference")


def to_csv_response(rows: list[dict[str, Any]], filename: str):
    import csv
    import io

    from fastapi.responses import Response

    buf = io.StringIO()
    if rows:
        w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()), extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})

"""Build walkthrough.html from the real reports of a demo run: every number on the page comes from a gear.

python3 walkthrough.py   (from backlot/demo/)
"""

from __future__ import annotations

import json
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
SERIES = HERE / "lab/puntata/serie/low-signal"
EPISODE = HERE / "lab/puntata/episodi/EP-001_static"
CHOSEN = {"S06-B04": 2}
ROUTE_LABEL = {"codice": "codice · rig SVG", "previz": "previz · Blender → restyle"}
DRIFT_LABEL = {
    "length": "durata diversa dal copione",
    "not-built": "non ancora costruito",
    "render-length": "render più corto dello shot",
    "not-rendered": "non ancora renderizzato",
}
# How open each Rhubarb-style mouth shape is, 0 closed .. 1 wide.
MOUTH_OPEN = {"X": 0.05, "A": 0.1, "B": 0.35, "C": 0.6, "D": 1.0, "E": 0.7, "F": 0.3, "G": 0.25, "H": 0.5}


def load(path: Path):
    return json.loads(path.read_text())


def rel(path: Path) -> str:
    return path.relative_to(HERE).as_posix()


def finding_cards(findings: list[dict], kind: str) -> str:
    if not findings:
        return '<div class="ok-card">Nessun problema trovato.</div>'
    cards = []
    for f in findings:
        where = f.get("shot") or (
            f"scena {f['scene']}, riga {f['line']}" if "scene" in f else f"ep {f.get('episode', '')}"
        )
        quote = f"<q>{escape(f['quote'])}</q>" if f.get("quote") else ""
        cards.append(
            f'<div class="err-card {kind}"><b>{escape(f["rule"])}</b><span>{escape(str(where))}</span>'
            f"{quote}<p>{escape(f['message'])}</p></div>"
        )
    return "".join(cards)


def story_section() -> str:
    bible, arc = load(SERIES / "bible.json"), load(SERIES / "arc.json")
    eps = "".join(
        f'<li><b>Ep {e["n"]} · {escape(e["day"])}</b><span class="batt">{escape(e["battery"])}</span>'
        f"<p>{escape(e['synopsis'])}</p><em>{escape(e['cliffhanger'])}</em></li>"
        for e in arc["episodes"]
    )
    rules = "".join(f"<li>{escape(r)}</li>" for r in bible["world_rules"])
    cast = "".join(
        f"<li><b>{escape(k)}</b> · voce <code>{escape(c['voice'])}</code> — {escape(c['role'])}</li>"
        for k, c in bible["characters"].items()
    )
    return f"""
<section id="storia"><h2><span>0</span> La storia</h2>
<p class="lead">«{escape(bible["theme"])}» — una radio pirata in una città allagata. Scritta per questa prova:
la <b>bible</b> fissa le regole del mondo, l'<b>arco</b> la stagione, il <b>copione</b> l'episodio.</p>
<div class="grid2"><div class="panel"><h3>Regole del mondo (bible.json)</h3><ul>{rules}</ul><h3>Cast</h3><ul>{cast}</ul></div>
<div class="panel"><h3>Arco della stagione (arc.json)</h3><ol class="arc">{eps}</ol></div></div></section>"""


def redpen_section() -> str:
    v1, v2 = load(OUT / "1-redpen-v1.json"), load(OUT / "1-redpen.json")
    return f"""
<section id="redpen"><h2><span>1</span> Red Pen <small>legge il copione come un editor severo</small></h2>
<p class="lead">Cerca lo <i>slop</i>: emozioni dichiarate invece che mostrate, frasi fatte, battute troppo lunghe.
Le regole sono gratuite e istantanee; il giudice LLM (facoltativo, a chiave) qui è spento.</p>
<div class="beforeafter"><div><h3>Bozza <em>ep01-static.v1.fountain</em></h3>{finding_cards(v1["findings"], "pen")}</div>
<div class="arrow">l'autore riscrive →</div><div><h3>Versione finale</h3>{finding_cards(v2["findings"], "pen")}</div></div>
<p class="you"><b>Cosa fa lei:</b> legge le citazioni e riscrive la battuta. Red Pen non riscrive mai al posto suo.</p></section>"""


def chekhov_section() -> str:
    v1, v2 = load(OUT / "2-chekhov-v1.json"), load(OUT / "2-chekhov-v2.json")
    fixes = [
        ("12% → 8%", "12% → 9%", "la batteria sullo schermo segue l'arco"),
        ("voce am_michael", "voce am_adam", "Teo parla con la voce della bible"),
        (
            "«Play this one for my brother»",
            "«Play the song for my brother»",
            "il teaser di S01 viene ripagato parola per parola",
        ),
    ]
    rows = "".join(
        f"<tr><td><s>{escape(a)}</s></td><td>{escape(b)}</td><td>{escape(c)}</td></tr>" for a, b, c in fixes
    )
    return f"""
<section id="chekhov"><h2><span>2</span> Chekhov <small>controlla che la storia mantenga le sue promesse</small></h2>
<p class="lead">«Se nel primo atto c'è un fucile, nel terzo deve sparare.» Confronta copione, bible e arco:
batteria, teaser, cliffhanger, timeline, voci, luoghi. Nella bozza avevo messo <b>tre errori apposta</b>.</p>
<div class="beforeafter"><div><h3>Bozza · {v1["errors"]} errori · cancello <b class="red">chiuso</b></h3>{finding_cards(v1["findings"], "chk")}</div>
<div class="arrow">correzioni →</div><div><h3>Copione corretto · cancello <b class="green">aperto</b></h3>{finding_cards(v2["findings"], "chk")}
<table class="fix"><tr><th>prima</th><th>dopo</th><th>perché</th></tr>{rows}</table></div></div>
<p class="you"><b>Cosa fa lei:</b> decide se l'errore è un refuso o un mistero voluto; nel secondo caso lo scrive nella bible.</p></section>"""


def render_for(shot_id: str) -> Path | None:
    clips = sorted((EPISODE / "render").glob(f"{shot_id}_v*.mp4"))
    return clips[-1] if clips else None


def shotcaller_section() -> str:
    plan, script = load(OUT / "3-shotplan.json"), load(SERIES / "episodes/ep01/script.json")
    by_id = {s["id"]: s for s in script["shots"]}
    drift: dict[str, list[dict]] = {}
    for d in plan["drift"]:
        drift.setdefault(d["shot"], []).append(d)
    total = script["target_seconds"]
    strip, cards = [], []
    for s in plan["shots"]:
        src = by_id[s["id"]]
        width = (src["t"][1] - src["t"][0]) / total * 100
        flag = " drift" if s["id"] in drift else ""
        strip.append(
            f'<a href="#c-{s["id"]}" class="seg {s["route"]}{flag}" style="width:{width:.2f}%">{s["id"]}</a>'
        )
        clip = render_for(s["id"])
        media = (
            f'<video src="{rel(clip)}" muted loop autoplay playsinline></video><small>{clip.name}</small>'
            if clip
            else '<div class="noclip">nessun render</div>'
        )
        badges = (
            "".join(
                f"<li>⚠ {escape(DRIFT_LABEL.get(d['kind'], d['kind']))}<br><small>{escape(d['message'])}</small></li>"
                for d in drift.get(s["id"], [])
            )
            or "<li class='okline'>✓ copione = costruito = render</li>"
        )
        reasons = ", ".join(escape(r) for r in s["reasons"])
        cards.append(f"""<article id="c-{s["id"]}" class="shot {s["route"]}"><div class="media">{media}</div>
<div><h4>{s["id"]} · <span class="route">{ROUTE_LABEL[s["route"]]}</span></h4>
<p class="act">{escape(src["action"])}</p><p class="cam">camera: {escape(src.get("camera", ""))}</p>
<p class="why">perché: {reasons}</p>
<p class="dur">copione {s["planned_s"]} s · costruito {s["built_s"] if s["built_s"] is not None else "—"} s</p>
<ul class="drift">{badges}</ul></div></article>""")
    return f"""
<section id="shotcaller"><h2><span>3</span> Shot Caller <small>decide come girare ogni inquadratura</small></h2>
<p class="lead">Per ogni shot sceglie la via di produzione e dice perché: <b class="c-codice">codice</b> (rig SVG di Puntata,
economico) o <b class="c-previz">previz</b> (blocco 3D in Blender e restyle, per camera e corpi in movimento).
Poi confronta copione, shot costruiti (<code>Sxx.ts</code>) e render (<code>Sxx_vNNN.mp4</code>).</p>
<div class="strip">{"".join(strip)}</div><div class="ticks"><span>0 s</span><span>{total} s</span></div>
<div class="shots">{"".join(cards)}</div>
<p class="you"><b>Cosa fa lei:</b> può forzare la via con <code>"via": "codice"</code> nel copione; gli scarti le dicono
cosa rifare in Puntata (qui S04 è stato costruito più corto, S07 manca, S05 e S06 non sono renderizzati).
In questa demo gli shot sono segnaposto con la sola durata e i render sono rettangoli colorati.</p></section>"""


def mouth_strip(cues: list[dict], duration: float) -> str:
    return "".join(
        f'<i style="width:{(c["end"] - c["start"]) / duration * 100:.2f}%;'
        f'--o:{MOUTH_OPEN.get(c["value"], 0.3)}" title="{c["value"]}"></i>'
        for c in cues
    )


def taketwo_section() -> str:
    takes = load(EPISODE / "audio/takes/takes.json")
    plan = {s["id"]: s for s in load(OUT / "3-shotplan.json")["shots"]}
    voci = {
        r.split("|")[1].strip(): r.split("|")[5].strip()
        for r in (EPISODE / "VOCI.md").read_text().splitlines()
        if r.startswith("| S")
    }
    blocks = []
    for line in dict.fromkeys(t["line"] for t in takes):
        shot = plan[line.split("-")[0]]
        length = shot["built_s"] or shot["planned_s"]
        rows = []
        for t in (x for x in takes if x["line"] == line):
            pct = min(t["seconds"] / length * 100, 100)
            chosen = CHOSEN.get(line) == t["n"]
            rows.append(f"""<div class="take{" chosen" if chosen else ""}{"" if t["fits"] else " nofit"}">
<b>take {t["n"]}</b><span>{t["speed"]}×</span>
<audio controls preload="none" src="{rel(EPISODE / "audio/takes" / t["wav"])}"></audio>
<div class="fit"><div style="width:{pct:.1f}%"></div><em style="left:{max(0, (length - 0.4) / length * 100):.1f}%"></em></div>
<span>{t["seconds"]} s / {length} s {"✓" if t["fits"] else "✗ niente respiro"}</span>{"<strong>scelta</strong>" if chosen else ""}</div>""")
        blocks.append(
            f'<div class="line"><h4>{line} · <q>{escape(voci.get(line, ""))}</q></h4>{"".join(rows)}</div>'
        )
    cues = load(EPISODE / "audio/S06-B04.bocche.json")
    return f"""
<section id="taketwo"><h2><span>4</span> Take Two <small>registra più take, lei sceglie</small></h2>
<p class="lead">Ogni battuta di <code>VOCI.md</code> viene letta da Kokoro (in locale, gratis) a tre velocità. La barra
mostra quanto della durata dello shot occupa la take; la linea verticale è il margine di 0,4 s per respirare.</p>
{"".join(blocks)}
<div class="panel lips"><h3>Dopo la scelta: <code>taketwo pick … S06-B04 2</code></h3>
<p>La take diventa <code>audio/S06-B04.wav</code> e il lip-sync di Puntata calcola le bocche
(<code>S06-B04.bocche.json</code>, {len(cues["mouthCues"])} forme in {cues["duration"]:.2f} s). Premi play: la bocca segue la voce.</p>
<div class="mouthbox"><svg viewBox="0 0 120 80"><ellipse id="mouth" cx="60" cy="40" rx="34" ry="3"/></svg>
<div><audio id="lipaudio" controls src="{rel(EPISODE / "audio/S06-B04.wav")}"></audio>
<div class="cues">{mouth_strip(cues["mouthCues"], cues["duration"])}</div></div></div></div>
<script>const CUES={json.dumps(cues["mouthCues"])},OPEN={json.dumps(MOUTH_OPEN)};
const a=document.getElementById('lipaudio'),m=document.getElementById('mouth');
function tick(){{const c=CUES.find(c=>a.currentTime>=c.start&&a.currentTime<c.end);m.setAttribute('ry',3+30*(c?OPEN[c.value]??.3:0.05));
if(!a.paused)requestAnimationFrame(tick)}}a.addEventListener('play',tick);a.addEventListener('seeked',tick);</script>
<p class="you"><b>Cosa fa lei:</b> ascolta e sceglie. Le take marcate ✗ non lasciano respiro nello shot.</p></section>"""


def backlot_section() -> str:
    run_dir = max((OUT / "runs/ep01").iterdir())
    run = load(run_dir / "run.json")
    what = {"continuity": "Chekhov · cancello", "shot-plan": "Shot Caller", "voice-takes": "Take Two"}
    steps = "".join(
        f'<li class="{"ok" if s["code"] == 0 else "ko"}"><b>{what[s["stage"]]}</b>'
        f"<span>{'ok' if s['code'] == 0 else 'exit ' + str(s['code'])}</span><code>{s['report']}</code></li>"
        for s in run["stages"]
    )
    return f"""
<section id="backlot"><h2><span>5</span> Backlot <small>un comando, tutta la catena</small></h2>
<p class="lead">Quello che sopra ho fatto a mano, Backlot lo fa in un colpo e conserva ogni report in
<code>{escape(rel(run_dir))}</code>. Se Chekhov trova errori, si ferma lì.</p>
<pre>backlot run 1 --lab demo/lab --series low-signal --voices</pre>
<ol class="pipe">{steps}</ol>
<p>Stessa catena in container (<code>docker build</code> → immagine <code>backlot:0.1.0</code>) o come Job Kubernetes
(<code>k8s/job.yaml</code>, serie montata in sola lettura). Il render resta in Puntata: <code>npm run render</code>.</p></section>"""


CSS = """
:root{--ink:#f3e9d8;--dim:#a99f92;--bg:#0f1420;--panel:#171e2e;--line:#263049;--amber:#ffb347;--red:#ff6b6b;--green:#5fd39a;--previz:#b18cff;--codice:#4fc3f7}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 ui-serif,Georgia,serif}
header{padding:56px 8vw 32px;border-bottom:1px solid var(--line);background:radial-gradient(ellipse at 20% 0,#2a2140,transparent 60%)}
header h1{font:700 clamp(2.4rem,6vw,4.6rem)/1 ui-monospace,Menlo,monospace;margin:0;letter-spacing:-.02em}
header h1 b{color:var(--amber);text-shadow:0 0 18px #ffb34788}header p{color:var(--dim);max-width:60ch}
nav{position:sticky;top:0;z-index:5;display:flex;gap:4px;padding:10px 8vw;background:#0f1420ee;backdrop-filter:blur(6px);border-bottom:1px solid var(--line);font:13px ui-monospace,Menlo,monospace;overflow-x:auto}
nav a{color:var(--ink);text-decoration:none;padding:6px 12px;border:1px solid var(--line);border-radius:99px;white-space:nowrap}nav a:hover{border-color:var(--amber);color:var(--amber)}
section{padding:48px 8vw;border-bottom:1px solid var(--line)}
h2{font:700 1.8rem ui-monospace,Menlo,monospace;margin:0 0 8px}h2 span{display:inline-grid;place-items:center;width:1.6em;height:1.6em;border-radius:50%;background:var(--amber);color:#111;margin-right:10px;font-size:.8em}
h2 small{font:italic 400 1rem ui-serif,Georgia,serif;color:var(--dim);margin-left:8px}h3{font:600 .95rem ui-monospace,Menlo,monospace;color:var(--amber)}
.lead{max-width:75ch;color:#d9cfbf}.you{border-left:3px solid var(--amber);padding:6px 14px;background:#ffb34712;max-width:80ch}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:20px}.panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px 20px}
.arc li{margin-bottom:10px}.arc p{margin:2px 0;color:var(--dim)}.arc em{color:var(--amber)}.batt{float:right;font:12px ui-monospace,monospace;background:#000;color:var(--green);padding:2px 8px;border-radius:4px}
.beforeafter{display:grid;grid-template-columns:1fr auto 1fr;gap:18px;align-items:start}.arrow{align-self:center;color:var(--amber);font:14px ui-monospace,monospace}
.err-card{background:#2a1620;border:1px solid #5a2a35;border-radius:10px;padding:10px 14px;margin:8px 0}.err-card b{color:var(--red);font:600 13px ui-monospace,monospace}
.err-card span{float:right;color:var(--dim);font:12px ui-monospace,monospace}.err-card q{display:block;font-style:italic;background:#ff6b6b22;padding:2px 6px;margin:4px 0}.err-card p{margin:4px 0 0}
.ok-card{background:#13281f;border:1px solid #275a40;color:var(--green);border-radius:10px;padding:14px;font:600 14px ui-monospace,monospace}
.red{color:var(--red)}.green{color:var(--green)}.fix{width:100%;border-collapse:collapse;margin-top:12px;font-size:14px}.fix td,.fix th{border-bottom:1px solid var(--line);padding:6px;text-align:left}.fix s{color:var(--red)}
.strip{display:flex;height:48px;border-radius:8px;overflow:hidden;margin-top:18px}.seg{display:grid;place-items:center;color:#111;font:700 13px ui-monospace,monospace;text-decoration:none;border-right:2px solid var(--bg)}
.seg.codice{background:var(--codice)}.seg.previz{background:var(--previz)}.seg.drift{background-image:repeating-linear-gradient(45deg,transparent 0 6px,#0004 6px 9px)}
.ticks{display:flex;justify-content:space-between;color:var(--dim);font:12px ui-monospace,monospace}.c-codice{color:var(--codice)}.c-previz{color:var(--previz)}
.shots{display:grid;grid-template-columns:repeat(auto-fill,minmax(330px,1fr));gap:14px;margin:18px 0}
.shot{display:grid;grid-template-columns:90px 1fr;gap:12px;background:var(--panel);border:1px solid var(--line);border-top:4px solid var(--codice);border-radius:10px;padding:12px}
.shot.previz{border-top-color:var(--previz)}.shot h4{margin:0;font:700 14px ui-monospace,monospace}.route{font-weight:400;color:var(--dim)}
.media video,.noclip{width:90px;aspect-ratio:9/16;border-radius:6px;background:#000;display:grid;place-items:center;color:var(--dim);font:11px ui-monospace,monospace;text-align:center}.media small{font:10px ui-monospace,monospace;color:var(--dim)}
.act{margin:4px 0}.cam,.why,.dur{margin:2px 0;font:12px ui-monospace,monospace;color:var(--dim)}.drift{list-style:none;padding:0;margin:6px 0 0;font-size:13px;color:var(--amber)}.okline{color:var(--green)}
.line{margin:18px 0}.line h4{margin:0 0 6px;font:600 14px ui-monospace,monospace}.line q{font:italic 15px ui-serif,Georgia,serif;color:#d9cfbf}
.take{display:grid;grid-template-columns:60px 46px 260px 1fr 150px 60px;gap:10px;align-items:center;padding:6px 10px;border-radius:8px;font:13px ui-monospace,monospace}
.take audio{height:30px;width:100%}.take.chosen{background:#ffb3471c;outline:1px solid var(--amber)}.take strong{color:var(--amber)}.take.nofit span:last-of-type{color:var(--red)}
.fit{position:relative;height:10px;background:#000;border-radius:5px}.fit div{height:100%;background:var(--green);border-radius:5px}.take.nofit .fit div{background:var(--red)}.fit em{position:absolute;top:-4px;bottom:-4px;width:2px;background:var(--amber)}
.lips{margin-top:22px}.mouthbox{display:grid;grid-template-columns:160px 1fr;gap:18px;align-items:center}.mouthbox svg{background:#f3d9c0;border-radius:50%;width:160px}#mouth{fill:#5a1a2a;transition:ry 40ms}
.cues{display:flex;height:22px;margin-top:8px;border-radius:4px;overflow:hidden}.cues i{background:color-mix(in srgb,var(--amber) calc(var(--o)*100%),#222);border-right:1px solid var(--bg)}
pre{background:#000;color:var(--green);padding:12px 16px;border-radius:8px;overflow-x:auto}
.pipe{display:flex;gap:0;list-style:none;padding:0;flex-wrap:wrap}.pipe li{flex:1;min-width:180px;background:var(--panel);border:1px solid var(--line);padding:14px;position:relative}
.pipe li.ok{border-top:4px solid var(--green)}.pipe li.ko{border-top:4px solid var(--red)}.pipe li b{display:block}.pipe li span{color:var(--green);font:600 13px ui-monospace,monospace}.pipe code{display:block;color:var(--dim);font-size:12px}
.chain{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:20px;font:13px ui-monospace,monospace}.chain a{padding:8px 12px;border:1px solid var(--amber);border-radius:8px;color:var(--ink);text-decoration:none}.chain i{color:var(--dim)}
code{font-family:ui-monospace,Menlo,monospace;font-size:.88em;color:#ffd79a}
@media (max-width:900px){.grid2,.beforeafter{grid-template-columns:1fr}.take{grid-template-columns:1fr 1fr}.take audio{grid-column:1/-1}}
@media (prefers-reduced-motion:reduce){#mouth{transition:none}}
"""


def page() -> str:
    chain = " <i>→</i> ".join(
        f'<a href="#{a}">{n}</a>'
        for a, n in [
            ("storia", "storia"),
            ("redpen", "Red Pen"),
            ("chekhov", "Chekhov"),
            ("shotcaller", "Shot Caller"),
            ("taketwo", "Take Two"),
            ("backlot", "Backlot"),
        ]
    )
    return f"""<!DOCTYPE html><html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LOW SIGNAL · gli ingranaggi al lavoro</title><style>{CSS}</style></head><body>
<header><h1>LOW <b>SIGNAL</b></h1><p>Una storia nuova, scritta per collaudare gli ingranaggi di ZANZŌ. Segua l'episodio 1
dalla pagina al microfono: a ogni tappa, cosa fa l'ingranaggio, cosa ha trovato e cosa resta a lei.</p>
<div class="chain">{chain} <i>→ Puntata render</i></div></header>
<nav>{chain.replace(" <i>→</i> ", "")}</nav>
{story_section()}{redpen_section()}{chekhov_section()}{shotcaller_section()}{taketwo_section()}{backlot_section()}
</body></html>"""


if __name__ == "__main__":
    target = HERE / "walkthrough.html"
    target.write_text(page())
    print(target)

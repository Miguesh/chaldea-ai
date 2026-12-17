from html import escape
from string import Template

from chaldea_ai.application.contracts import AccountExport
from chaldea_ai.domain.account import OwnedServant
from chaldea_ai.domain.evidence import Evidence

_PAGE = Template("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy"
      content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>CHALDE.AI | $display_name</title>
<style>
:root { color-scheme: light; font-family: system-ui, sans-serif; background: #f5f4ed;
color: #122b2a; }
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; }
header { background: #102e2c; color: #fff; padding: 3rem max(1.25rem, calc((100vw - 68rem) / 2)); }
header a { color: #aee9c8; font-weight: 750; }
h1 { margin: 1.2rem 0 .4rem; font: 600 clamp(2.2rem, 7vw, 4.3rem)/1 Georgia, serif;
overflow-wrap: anywhere; }
header p { margin-bottom: 0; color: #ceefdf; }
main { max-width: 70rem; margin: auto; padding: 1.25rem; }
.metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(9rem, 1fr)); gap: 1rem; }
.metrics div { border: 1px solid #c7d9d1; background: #fff; border-radius: .75rem; padding: 1rem; }
dt { color: #3b5754; font-weight: 600; }
dd { margin: .35rem 0 0; font-size: 1.45rem; font-weight: 750; }
section { margin: 2rem 0; }
h2 { margin-bottom: .6rem; font-family: Georgia, serif; font-size: 1.8rem; }
.filters { display: flex; gap: .75rem; flex-wrap: wrap; align-items: center; padding: .6rem 0; }
input, select { min-height: 2.5rem; max-width: 100%; border: 1px solid #668783;
border-radius: .35rem;
padding: .45rem .6rem; font: inherit; background: #fff; color: inherit; }
:focus-visible { outline: 3px solid #008365; outline-offset: 3px; }
.scroll { overflow: auto; border: 1px solid #c7d9d1; border-radius: .75rem; background: white; }
table { border-collapse: collapse; width: 100%; text-align: left; }
th, td { padding: .8rem 1rem; border-bottom: 1px solid #e0ebe7; vertical-align: top; }
tr:last-child td { border-bottom: 0; }
thead { background: #e4efe8; }
small { display: block; margin-top: .25rem; color: #3b5754; overflow-wrap: anywhere; }
.state { display: inline-block; padding: .14rem .46rem; border-radius: .35rem;
background: #e4efe8; }
.unknown { background: #f1ead4; color: #624b15; }
footer { color: #3b5754; margin-top: 3rem; }
</style>
</head>
<body>
<header><a href="#roster">CHALDE.AI</a>
<h1>$display_name</h1><p>$region · Local account snapshot</p></header>
<main>
<dl class="metrics">
<div><dt>Servants</dt><dd>$servants</dd></div>
<div><dt>Craft Essences</dt><dd>$essences</dd></div>
<div><dt>Unknown Servant levels</dt><dd>$unknown</dd></div>
<div><dt>Team cost limit</dt><dd>$team_cost</dd></div>
</dl>
<section id="roster" aria-labelledby="roster-heading">
<h2 id="roster-heading">Roster</h2>
<div class="filters" id="filters" hidden>
<label for="query">Find an owned item</label>
<input type="search" id="query" placeholder="Name or owned ID">
<label for="kind">Type</label>
<select id="kind"><option value="">All</option><option value="servant">Servant</option>
<option value="craft_essence">Craft Essence</option></select>
</div>
<p id="matches" role="status"></p>
<div class="scroll" tabindex="0" role="region" aria-label="Owned roster">
<table><thead><tr><th scope="col">Owned item</th><th scope="col">Type</th>
<th scope="col">Level</th><th scope="col">NP level</th><th scope="col">Catalog</th></tr></thead>
<tbody>$rows</tbody></table>
</div>
</section>
<footer>Private export · Open a fresh export to view later account edits.</footer>
</main>
<script>
const filters = document.querySelector('#filters');
filters.removeAttribute('hidden');
const query = document.querySelector('#query');
const kind = document.querySelector('#kind');
const rows = [...document.querySelectorAll('tbody tr[data-kind]')];
function filter() {
  let count = 0;
  for (const row of rows) {
    const shown = (!kind.value || row.dataset.kind === kind.value) &&
      row.textContent.toLowerCase().includes(query.value.trim().toLowerCase());
    row.hidden = !shown;
    count += Number(shown);
  }
  document.querySelector('#matches').textContent = count + ' owned items shown';
}
query.addEventListener('input', filter);
kind.addEventListener('change', filter);
filter();
</script>
</body>
</html>
""")


def _evidence(value: Evidence[int]) -> str:
    if value.value is None:
        return '<span class="state unknown">Unknown</span>'
    return f'{value.value} <small class="state">{value.status.value.capitalize()}</small>'


def render_dashboard(backup: AccountExport) -> bytes:
    profile = backup.account.profile
    catalog = {
        entry.reference: (entry.name, release.snapshot.synthetic)
        for release in backup.catalog
        for entry in release.entries
    }
    rows = []
    for item in backup.account.owned:
        name, synthetic = catalog[item.reference]
        is_servant = isinstance(item, OwnedServant)
        np = _evidence(item.np_level) if isinstance(item, OwnedServant) else "—"
        kind = "Servant" if is_servant else "Craft Essence"
        source = "Synthetic" if synthetic else "Regional snapshot"
        rows.append(
            f'<tr data-kind="{item.reference.kind}"><td><strong>{escape(name)}</strong>'
            f"<small>{item.id}</small></td><td>{kind}</td><td>{_evidence(item.level)}</td>"
            f"<td>{np}</td><td>{source}<small>{escape(item.reference.snapshot_id)}</small></td></tr>"
        )
    return _PAGE.substitute(
        display_name=escape(profile.display_name),
        region=profile.region,
        servants=len(backup.account.servants),
        essences=len(backup.account.craft_essences),
        unknown=sum(s.level.value is None for s in backup.account.servants),
        team_cost=_evidence(profile.team_cost_limit),
        rows="\n".join(rows) or '<tr><td colspan="5">No owned items recorded.</td></tr>',
    ).encode()

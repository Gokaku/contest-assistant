'use strict';
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
// every change carries this header; another website can't set it (CSRF protection on the server)
const api = (p, o={}) => fetch('api/' + p, {headers:{'Content-Type':'application/json', 'X-Contest-Assistant':'1'}, ...o}).then(r => r.json());
let tab = 'new';
let renderVersion = 0;
let MIN_SCORE = 60;
const SORTS = [['recommended','Recommended'],['ending','Ending soon'],['value','Highest value'],['newest','Newest']];
let SORT = 'recommended';
try { const saved = localStorage.getItem('ca-sort'); if(SORTS.some(([k]) => k === saved)) SORT = saved; } catch {}
// "Open giveaway" links carry a signed marker for the auto-fill script. The add-on only signs giveaways
// that passed the legit check and use HTTPS; links that aren't http(s) are never rendered as links.
function safeUrl(u){ return /^https?:\/\//i.test(u || '') ? u : '#'; }
function openHref(g){
  const url = safeUrl(g.url_final || g.url);
  if(!g.open_sig || url === '#') return url;
  return url + (url.includes('#') ? '&' : '#') + `ca=${g.id}~${g.open_host}~${g.open_exp}~${g.open_sig}`;
}

const today = () => new Date().toISOString().slice(0,10);
const DF = new Intl.DateTimeFormat('en-GB', {day:'numeric', month:'short', year:'numeric'});
const fmtDate = iso => iso ? DF.format(new Date(iso + 'T12:00:00')) : '';
const fmtDay = ts => DF.format(new Date(ts*1000));
const fmtTs = ts => ts ? new Date(ts*1000).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'short'}) : 'never';
const daysLeft = iso => { const d = Math.ceil((new Date(iso) - new Date(today()))/864e5); return d<=0 ? 'Ends today' : d===1 ? 'Ends tomorrow' : `Ends in ${d} days`; };
const plural = (n, one, many) => `${n} ${n===1 ? one : many}`;
const fmtEuro = v => new Intl.NumberFormat('de-DE', {style:'currency', currency:'EUR', maximumFractionDigits: v % 1 ? 2 : 0}).format(v || 0);

function toast(msg){ const t=$('#toast'); t.textContent=msg; t.style.display='block'; clearTimeout(toast.h); toast.h=setTimeout(()=>t.style.display='none',4500); }

async function stats(){
  const s = await api('status'); const c = s.counts;
  MIN_SCORE = s.min_score ?? 60;
  const neu = c.new||0, ent = c.entered||0, win = c.won||0;
  const due = c.daily_due||0;
  const stat = (v, l, cls, id) => `<div class="stat" data-stat="${id}"><span class="v ${v ? cls : ''}">${v}</span><span class="l">${l}</span></div>`;
  $('#summary').innerHTML = stat(neu,'New','','new') + stat(due,'Today','hot','today') + stat(ent,'Entered','','entered') + stat(win,'Won','win','won');
  $('#sub').textContent = due ? `${plural(due,'daily giveaway','daily giveaways')} to enter again today`
    : neu ? `${plural(neu,'new giveaway','new giveaways')} waiting for you` : 'Nothing new right now';
  document.querySelectorAll('[data-c]').forEach(el => { const v = c[el.dataset.c]||0; el.textContent = v || ''; });
  return s;
}

function isEnded(g){ return g.active === 'ended' || (g.ends && g.ends < today()); }

function chips(g, rank=-1){
  const out = [];
  if(g.status === 'new' && typeof g.recommend === 'number'){
    // "Your interest" and "Ends soon" already have their own chips
    const why = (g.reasons||[]).filter(r => r !== 'Your interest' && r !== 'Ends soon').slice(0, 3);
    const top = SORT === 'recommended' && rank >= 0 && rank < 3 && g.recommend >= 60;
    if(top || why.length) out.push(`<li class="chip" data-testid="recommend" title="Recommendation ${g.recommend} of 100">${top ? '★ Top pick' : 'Why'}${why.length ? ': ' + esc(why.join(', ')) : ''}</li>`);
  }
  // Onyx: only one coloured value per card – a due daily entry wins over the end date
  const dueToday = g.daily && g.status === 'entered' && !isEnded(g) &&
    !(g.last_entry_at && new Date(g.last_entry_at*1000).toDateString() === new Date().toDateString());
  if(g.status === 'won') {}                                   // the stamp says it all
  else if(isEnded(g)) out.push('<li class="chip">Ended</li>');
  else if(g.active === 'running') out.push(`<li class="chip ${dueToday || g.status === 'won' ? '' : 'go'}" ${g.ends ? `title="Ends ${fmtDate(g.ends)}"` : ''}>${g.ends ? daysLeft(g.ends) + ', ' + fmtDate(g.ends) : 'Running'}</li>`);
  else out.push('<li class="chip">End date unknown</li>');

  out.push(g.entered_at
    ? `<li class="chip">✓ Entered ${fmtDay(g.entered_at)}${g.entries > 1 ? `, ${g.entries} times` : ''}</li>`
    : '<li class="chip">Not entered yet</li>');
  if(g.daily){
    const today_ = g.last_entry_at && new Date(g.last_entry_at*1000).toDateString() === new Date().toDateString();
    out.push(g.status === 'entered' && !isEnded(g)
      ? (today_ ? '<li class="chip">✓ Done for today</li>'
         : `<li class="chip go">${g.advent ? 'Advent: open today’s door' : 'Daily: enter again today'}</li>`)
      : `<li class="chip">${g.advent ? 'Advent calendar, a new door every day' : 'Daily giveaway'}</li>`);
  }
  if(g.status === 'ignored') out.push('<li class="chip">You ignored this</li>');
  const category = g.prize_kind || g.category;
  if(category && CATS[category]) out.push(`<li class="chip">${esc(CATS[category])}${g.interest ? ', your interest' : ''}</li>`);
  if(g.advertised_value) out.push(`<li class="chip">Advertised value ${fmtEuro(g.advertised_value)}</li>`);
  if(g.prizes > 1) out.push(`<li class="chip">${g.prizes} winners</li>`);
  if(g.answer && (g.status === 'new' || g.status === 'entered')) out.push(`<li class="chip">Answer hint: ${esc(g.answer)}</li>`);
  if(g.deletion_requested_at) out.push(`<li class="chip">Data deletion requested ${fmtDay(g.deletion_requested_at)}</li>`);

  if(g.entered_at || g.status === 'won'){
    const res = {
      'win reported':'<li class="chip win">Win reported by mail</li>',
      'not won':'<li class="chip lost">Not won</li>',
      'no message':'<li class="chip">No win mail, probably not won</li>'
    }[g.result];
    out.push(res || (g.status === 'won' ? '<li class="chip win">Won</li>'
      : isEnded(g) ? '<li class="chip">Waiting for the draw</li>' : '<li class="chip">Result open</li>'));
  }
  return `<ul class="chips">${out.join('')}</ul>`;
}

function checks(g){
  const good = (g.good||[]).map(t => `<span>${esc(t)}</span>`);
  const bad = (g.flags||[]).map(t => `<span class="bad">${esc(t)}</span>`);
  if(!good.length && !bad.length) return '';
  return `<div class="checks">${good.length ? 'Found: ' + good.join('') : ''}${good.length && bad.length ? '. ' : ''}${bad.length ? 'Watch out: ' + bad.join('') : ''}</div>`;
}

function entryEvidence(g){
  const proof = g.entry_evidence || {};
  const facts = Object.values(proof);
  if(!facts.length) return '';
  const fields = [['purchase', 'purchase proof'], ['address', 'postal address'], ['phone', 'phone number']];
  const observed = fields.filter(([key]) => proof[key]?.state === 'observed').map(([, label]) => label);
  const headline = fields.filter(([key]) => proof[key] && proof[key].state !== 'observed').map(([key]) => proof[key].label);
  if(observed.length) headline.push(`No required fields for ${observed.join(', ')} in the visible form`);
  const method = proof.instagram || proof.account || proof.newsletter || proof.quiz;
  if(method) headline.push(method.label);
  return `${headline.length ? `<p class="entry-summary">${headline.map(esc).join(' · ')}</p>` : ''}
  <details class="entry-proof"><summary>Entry requirements and sources</summary>
    <ul>${facts.map(f => `<li><strong>${esc(f.label)}</strong>
      ${f.excerpt ? `<q>${esc(f.excerpt)}</q>` : ''}
      ${safeUrl(f.url) !== '#' ? `<a href="${esc(safeUrl(f.url))}" target="_blank" rel="noopener noreferrer">Source</a>` : ''}</li>`).join('')}</ul>
  </details>`;
}

function feedbackActions(g){
  const reasons = [['prize', 'Prize doesn’t interest me'], ['effort', 'Too much effort']];
  if(g.entry_effort === 'instagram') reasons.push(['instagram', 'Instagram entry']);
  return `<details class="feedback"><summary>Ignore with reason</summary><div class="row">
      ${reasons.map(([key, label]) => `<button class="b quiet" data-act="ignore" data-id="${g.id}"
        data-reason="${key}">${label}</button>`).join('')}</div></details>`;
}

function ticket(g, compact=false, rank=-1){
  const url = esc(openHref(g));
  const open = `<a class="b main" href="${url}" target="_blank" rel="noopener noreferrer" data-testid="open" data-open="${g.id}" data-title="${esc(g.title)}">Open giveaway</a>`;
  let actions = {
    new: `${open}<button class="b" data-act="enter" data-id="${g.id}">Entered</button>
          <button class="b quiet" data-act="ignore" data-id="${g.id}">Ignore</button>${feedbackActions(g)}`,
    entered: `${g.daily && !isEnded(g) ? `${open}<button class="b" data-act="today" data-id="${g.id}">Done for today</button>` : ''}
          <button class="b" data-act="won" data-id="${g.id}">Won</button>
          <button class="b" data-act="lost" data-id="${g.id}">Not won</button>
          <button class="b quiet" data-act="unenter" data-id="${g.id}">Not entered after all</button>
          <button class="b quiet" data-act="${g.daily ? 'notdaily' : 'daily'}" data-id="${g.id}">${g.daily ? 'Not a daily giveaway' : 'Mark as daily'}</button>
          ${isEnded(g) && !g.deletion_requested_at ? `<button class="b quiet" data-act="delete" data-id="${g.id}">Request data deletion</button>` : ''}`,
    won: `${prizeForm(g)}${g.received_at && !g.deletion_requested_at ? `<button class="b" data-act="delete" data-id="${g.id}">Request data deletion</button>` : ''}
          <button class="b quiet" data-act="unwon" data-id="${g.id}">Not won after all</button>`,
    filtered: `${open}<button class="b" data-act="restore" data-id="${g.id}">Show anyway</button>`,
    ignored: `${open}<button class="b" data-act="restore" data-id="${g.id}">Show again</button>`,
    expired: ''
  }[g.status] || '';
  if(compact) actions = `${open}<button class="b" data-act="today" data-id="${g.id}">Done for today</button>`;
  const cls = g.status === 'won' || g.status === 'entered' ? 'in' : isEnded(g) || g.status === 'expired' ? 'off' : '';
  const stamp = g.status === 'won' ? '<div class="stamp won">Won</div>' : g.status === 'entered' ? '<div class="stamp">Entered</div>' : '';
  return `<article class="ticket ${cls}" id="g${g.id}" data-testid="ticket">
    <div class="t-body">
      <div class="serial">Ticket No. ${String(g.id).padStart(6,'0')}</div>
      <h3 class="t-title">${esc(g.title)}</h3>
      <div class="domain">${esc(g.domain)}</div>
      ${g.prize_mention ? `<p class="prize-mention">${esc(g.prize_mention)}</p>` : ''}
      ${chips(g, rank)}${entryEvidence(g)}${checks(g)}
      ${actions ? `<div class="actions">${actions}</div>` : ''}
    </div>
    <div class="t-stub" title="Legitimacy score from 0 to 100">
      <span class="score ${g.score < 60 ? 'lo' : ''}">${g.score}</span><span class="score-l">Legit score</span>
    </div>
    ${stamp}
  </article>`;
}

let CATS = {};
async function loadCats(){ if(Object.keys(CATS).length) return; const r = await api('interests'); r.categories.forEach(c => CATS[c.key] = c.label); }

function prizeForm(g){
  return `<form class="prize" data-prize="${g.id}">
    <input name="prize" aria-label="Prize" placeholder="What did you win?" value="${esc(g.prize || '')}">
    <input name="value" aria-label="Value in euro" inputmode="decimal" placeholder="Value €" value="${g.prize_value != null ? esc(String(g.prize_value).replace('.', ',')) : ''}">
    <label class="tick"><input type="checkbox" name="received" ${g.received_at ? 'checked' : ''}> Received</label>
    <button class="b" type="submit">Save</button></form>`;
}

async function openDeletion(id){
  const g = await api('giveaways/' + id);
  const d = await api(`giveaways/${id}/privacy`);
  const mail = d.to ? `mailto:${encodeURIComponent(d.to)}?subject=${encodeURIComponent(d.subject)}&body=${encodeURIComponent(d.body)}` : '';
  $('#sheet').innerHTML = `<h2>Request data deletion</h2>
    <p>${d.to ? `Found on their website: <b>${esc(d.to)}</b>. Send this from your contest address, then tap “Mark as requested”.`
      : `No email address found on their website. Copy the text and send it through their contact form or imprint address.`}</p>
    <label class="lbl">Subject</label><div class="mailbox">${esc(d.subject)}</div>
    <label class="lbl">Text</label><div class="mailbox pre">${esc(d.body)}</div>
    <div class="row">${d.to ? `<a class="pb main" href="${esc(mail)}" id="delmail">Open in mail app</a>` : `<a class="pb main" href="${esc(safeUrl(g.url_final || g.url))}" target="_blank" rel="noopener noreferrer">Open their website</a>`}
      <button class="pb" id="delcopy">Copy text</button></div>
    <div class="row"><button class="pb" id="deldone">Mark as requested</button><button class="b quiet" id="delclose">Close</button></div>
    <p class="fine">A template, not legal advice. Organizers usually have one month to reply.</p>`;
  $('#sheetwrap').style.display = 'flex';
  $('#delcopy').onclick = async () => { try { await navigator.clipboard.writeText(`${d.subject}\n\n${d.body}`); toast('Text copied'); } catch { toast('Copy failed'); } };
  $('#deldone').onclick = async () => { await api(`giveaways/${id}/deletion-requested`, {method:'POST', body:JSON.stringify({done:true})}); closeSheet(); toast('Marked as requested'); render(); };
  $('#delclose').onclick = closeSheet;
}
function closeSheet(){ $('#sheetwrap').style.display = 'none'; $('#sheet').innerHTML = ''; }

const EMPTY = {
  new:['No new tickets right now','Add giveaway feeds under Setup, or paste a link above.'],
  ignored:['',''],
  entered:['No entries yet','Open a new giveaway, enter it, then tap Entered.'],
  won:['Nothing won yet','As soon as a win mail arrives, the ticket shows up here.'],
  expired:['Nothing expired',''], filtered:['Nothing filtered out','Dodgy giveaways and ones you ignored land here.']
};

async function detailsPanel(){
  const p = await api('profile');
  if(!p.length) return '';
  return `<details class="panel" id="mydetails"><summary><h2>My details</h2></summary>
    <p>For the Home Assistant app, where the bookmark doesn’t work: tap a field to copy it, then paste it into the form.</p>
    <ul class="copylist">${p.map(f => `<li><button data-copy="${esc(f.value)}"><small>${esc(f.label)}</small>${esc(f.value)}</button></li>`).join('')}</ul>
  </details>`;
}

async function showGiveaways(status, version=renderVersion){
  await loadCats();
  const [rows, daily, details] = await Promise.all([
    api('giveaways?status=' + status + (status === 'new' ? '&sort=' + SORT : '')),
    status === 'new' ? api('daily') : Promise.resolve([]),
    status === 'new' ? detailsPanel() : Promise.resolve('')]);
  let top = '';
  if(daily.length) top += `<h2 class="section-h">Enter again today</h2>
      <p class="section-p">These giveaways and advent calendars take one entry per day. Open one and enter. When you come back, the add-on asks and offers the next one.</p>
      ${daily.map(g => ticket(g, true)).join('')}<h2 class="section-h">New giveaways</h2>`;
  if(status === 'new') top += details + `<div class="panel">
      <h2>Check a link yourself</h2>
      <form class="row" id="addform"><input type="url" id="addurl" required placeholder="https://… giveaway page" aria-label="Giveaway link">
      <button class="pb main" type="submit">Check</button></form>
      <p>How it works: open a giveaway. With the auto-fill script (see Setup) the form is already filled and the entry is recorded when you submit. You solve the captcha and tick the boxes yourself.</p></div>`;
  if(status === 'won' && rows.length){
    const st = await api('stats');
    top = `<div class="summary small"><div class="stat"><span class="v win">${st.won}</span><span class="l">Won</span></div>
      <div class="stat"><span class="v">${st.received}</span><span class="l">Received</span></div>
      <div class="stat"><span class="v">${fmtEuro(st.value)}</span><span class="l">Total value</span></div></div>`;
  }
  if(status === 'entered') top = `<div class="row top">
      <button class="pb" data-run="recheck">Check end dates</button><button class="pb" data-run="mail">Check inbox</button></div>`;
  if(tab !== status || version !== renderVersion) return;
  const [h, p] = EMPTY[status];
  if(status === 'new' && rows.length > 1) top += `<div class="row top sorts" role="group" aria-label="Sort new giveaways">
      ${SORTS.map(([k, label]) => `<button class="pb${k === SORT ? ' main' : ''}" data-sort="${k}" aria-pressed="${k === SORT}">${label}</button>`).join('')}</div>`;
  $('#main').innerHTML = top + (rows.length ? rows.map((g, i) => ticket(g, false, i)).join('') : `<div class="empty"><strong>${h}</strong>${p}</div>`);
  const f = $('#addform'); if(f) f.onsubmit = addUrl;
}

async function addUrl(e){
  e.preventDefault();
  const inp = $('#addurl'), url = inp.value.trim(); if(!url) return;
  inp.disabled = true; toast('Checking the page …');
  const r = await api('giveaways', {method:'POST', body:JSON.stringify({url})});
  inp.disabled = false;
  if(r.error) toast(r.error); else toast(r.status === 'new' ? 'Added' : `Added as ${r.status}`);
  showGiveaways('new'); stats();
}

async function act(btn){
  const id = btn.dataset.id, a = btn.dataset.act, card = $('#g'+id);
  if(a === 'delete') return openDeletion(id);
  if(a === 'today'){
    await api(`giveaways/${id}/entered-today`, {method:'POST'});
    toast('Done for today'); render(); return stats();
  }
  if(a === 'daily' || a === 'notdaily'){
    await api(`giveaways/${id}/daily`, {method:'POST', body:JSON.stringify({daily: a === 'daily'})});
    toast(a === 'daily' ? 'Marked as daily giveaway' : 'No longer a daily giveaway'); return render();
  }
  if(a === 'lost'){
    await api(`giveaways/${id}/result`, {method:'POST', body:JSON.stringify({result:'not won'})});
    toast('Marked as not won'); return render();
  }
  const status = {enter:'entered', ignore:'ignored', won:'won', unenter:'new', unwon:'entered', restore:'new'}[a];
  const r = await api(`giveaways/${id}/status`, {method:'POST', body:JSON.stringify({status, reason: btn.dataset.reason})});
  if(!r.ok) return toast(r.error || 'Could not change status');
  if(a === 'ignore' && btn.dataset.reason){
    toast('Ignored');
    render(); return stats();
  }
  if(a === 'enter' || a === 'won'){
    card.classList.add('in');
    card.querySelector('.stamp')?.remove();
    card.insertAdjacentHTML('beforeend', `<div class="stamp thunk ${a==='won'?'won':''}">${a==='won'?'Won':'Entered'}</div>`);
    toast(a === 'won' ? 'Marked as won' : 'Marked as entered');
  } else {
    toast({ignore:'Ignored', unenter:'Moved back to New', unwon:'Moved back to Entered', restore:'Moved back to New'}[a]);
  }
  card.classList.add('leaving');
  setTimeout(() => { card.remove(); if(!document.querySelector('.ticket')) render(); }, matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 900);
  stats();
}

async function showMails(version=renderVersion){
  const rows = await api('mails');
  if(tab !== 'mails' || version !== renderVersion) return;
  const label = {win:'Possible win', suspicious:'Careful, probably a scam', confirmation:'Confirm your entry', lost:'Not won', entry:'Entry confirmed'};
  $('#main').innerHTML = `<div class="row top"><button class="pb" data-run="mail">Check inbox now</button></div>` +
    (rows.length ? rows.map(m => `<article class="mail ${m.kind}" data-testid="mail">
      <div class="m-kind">${label[m.kind]||m.kind}</div>
      <div class="m-subj">${esc(m.subject)}</div>
      <div class="m-meta">From ${esc(m.sender)}</div>
      <div class="m-meta">${m.giveaway_title ? 'Belongs to: <b>' + esc(m.giveaway_title) + '</b>' : 'Not matched to any of your giveaways'}</div>
      ${(m.flags||[]).length ? `<div class="m-warn">Warning signs: ${m.flags.map(esc).join(', ')}</div>` : ''}
      ${m.kind==='suspicious' ? '<div class="m-warn">Don’t pay anything and don’t share bank details. Real prizes never cost money.</div>' : ''}
      <div class="m-snip">${esc(m.snippet)}</div></article>`).join('')
    : '<div class="empty"><strong>No contest mails</strong>Wins, confirmations and rejections show up here automatically.</div>');
  const senders = await api('senders');
  if(tab !== 'mails' || version !== renderVersion || !senders.length) return;
  const stateTxt = s => s.status === 'unsubscribed' ? `Unsubscribed ${fmtDay(s.unsubscribed_at)}`
    : s.status === 'still_sending' ? 'Still sending after you unsubscribed – mark as spam in GMX' : `${plural(s.mails,'mail','mails')}`;
  $('#main').insertAdjacentHTML('beforeend', `<h2 class="section-h" id="newsletters">Newsletters</h2>
    <p class="section-p">Unsubscribe in one click when the sender signed the unsubscribe instructions. For browser-based requests, confirm when you have finished.</p>
    ${senders.map(s => `<article class="mail sender ${s.status}" data-testid="sender">
      <div class="m-subj">${esc(s.name || s.domain)}</div>
      <div class="m-meta">${esc(s.domain)}${s.giveaway_title ? ' – from: <b>' + esc(s.giveaway_title) + '</b>' : ''}</div>
      <div class="m-meta">${esc(stateTxt(s))}${s.verified ? '' : ' – sender not verified'}</div>
      ${s.status !== 'unsubscribed' ? `<div class="row"><button class="pb" data-unsub="${esc(s.domain)}">Unsubscribe</button>
        ${s.unsub_url || s.unsub_mailto ? `<button class="b quiet" data-unsub-done="${esc(s.domain)}">Mark as unsubscribed</button>` : ''}
        </div>` : ''}
    </article>`).join('')}`);
}

async function showSetup(version=renderVersion){
  const [s, bm] = await Promise.all([api('status'), api('bookmarklet')]);
  if(tab !== 'setup' || version !== renderVersion) return;
  const href = 'javascript:' + encodeURIComponent(bm.code);
  const st = k => { const x = s.state[k]; return `${fmtTs(x.last)}${x.error ? ` <span class="err">Error: ${esc(x.error)}</span>` : ''}`; };
  $('#main').innerHTML = `
  ${s.profile_missing.length ? `<div class="panel alert"><h2>Your details are missing</h2><p>Add these in the add-on’s Configuration tab: <b>${s.profile_missing.join(', ')}</b>. Then restart the add-on.</p></div>` : ''}
  <div class="panel" id="feeds"><h2>Giveaway sources</h2>
    <p><a href="https://github.com/Gokaku/contest-assistant#rss-feeds-und-suchvorlagen" target="_blank" rel="noopener noreferrer">RSS feeds and search templates</a></p>
    <p>The add-on checks these every few hours. The built-in ones are giveaway directories that were checked by hand.</p>
    <ul class="flist" id="builtin"></ul>
    <p>Add more: any RSS feed or a giveaway directory page. A Google Alert works too – create one at
      <a href="https://www.google.com/alerts?q=%22Gewinnspiel%22+%22Teilnahmeschluss%22" target="_blank" rel="noopener noreferrer">google.com/alerts</a>,
      set “Deliver to” to <b>RSS feed</b>, then paste the feed link here.</p>
    <form class="row" id="feedform"><input type="url" id="feedurl" required placeholder="https://… feed or directory page" aria-label="Feed link">
      <button class="pb main" type="submit">Add feed</button></form>
    <p id="feedmsg" role="status"></p>
    <ul class="flist" id="feedlist"></ul></div>
  <div class="panel"><h2>Inbox</h2>
    <p>${s.imap ? 'Your contest inbox is set up. The spam folder is found and checked automatically.' : '<span class="err">Not set up yet.</span> Add imap_server, imap_user and imap_password in the Configuration tab. Gmail needs an app password.'}</p>
    <div class="row"><button class="pb" id="imaptest">Test connection</button></div>
    <p id="imapmsg" role="status"></p></div>
  <div class="panel" id="script"><h2>Auto-fill script (recommended)</h2>
    <p>Fills the form as soon as you open a giveaway from here, and marks it as entered when you submit. You only solve the captcha, tick the boxes and tap submit.</p>
    <p>It only fills giveaways that passed the legit check, only on their own website and only over HTTPS. Hidden fields stay empty, and the page can’t read your details.</p>
    <ol class="steps">
      <li>On your phone, install <b>Firefox</b> and the <b>Tampermonkey</b> add-on (Firefox menu → Add-ons). On a computer, Tampermonkey works in any browser.</li>
      <li>Open Home Assistant in that browser, come back here and tap <b>Install script</b>. Tampermonkey asks you to confirm.</li>
      <li>Open giveaways from this list in that browser. Reports reach the add-on in your home network; away from home they’re sent later.</li>
    </ol>
    <div class="field"><label for="hahost">Home Assistant address in your home network</label>
      <input id="hahost" autocomplete="off" spellcheck="false" placeholder="e.g. 192.168.1.20 or homeassistant.local">
      <input id="haport" class="port" inputmode="numeric" aria-label="Report port"></div>
    <div class="row"><a class="pb main" id="instscript" href="#" target="_blank" rel="noopener noreferrer">Install script</a><button class="pb" id="cpyscript">Copy script</button></div>
    <p id="scripthelp" role="status"></p>
    <p id="scriptmsg">${s.last_report_at ? 'Last entry reported: ' + fmtTs(s.last_report_at) : 'No entries reported yet.'}</p>
    <div class="row"><button class="b quiet" id="resetkey">Reset secret key</button></div></div>
  <div class="panel"><h2>Set up the Fill in bookmark</h2>
    <p>The bookmark types your name, address and email into the giveaway form. It <b>never</b> submits anything. You solve the captcha, accept the terms and submit yourself.</p>
    <a class="bm" href="${href}" id="bm" data-testid="bookmarklet">Fill in</a>
    <ol class="steps">
      <li><b>On a computer:</b> drag the Fill in button to your bookmarks bar.</li>
      <li><b>On a phone (Chrome):</b> copy the code, bookmark any page, rename it to “Fill in” and paste the code as its URL.</li>
      <li>On the giveaway page, type “Fill in” into the address bar and pick the bookmark.</li>
    </ol>
    <div class="row"><button class="pb" id="cpy">Copy code</button></div>
    <p>If you change your details: restart the add-on and create the bookmark again.</p></div>
  <div class="panel"><h2>Automatic checks</h2>
    <p>Giveaway search, last run: ${st('search')}</p>
    <p>End dates, last run: ${st('recheck')}</p>
    <p>Inbox (${s.imap ? 'set up' : '<span class="err">not set up yet</span>'}), last run: ${st('mail')}</p>
    <div class="row"><button class="pb" data-run="search">Search now</button><button class="pb" data-run="recheck">Check end dates</button><button class="pb" data-run="mail">Check inbox</button></div></div>
  <div class="panel" id="interests"><h2>Your interests</h2>
    <p>Tap once for “want”, twice for “don’t want”. Wanted prizes come first, unwanted ones go to Filtered out.</p>
    <div class="cats" id="cats"></div>
    <button class="b quiet" id="resetfeedback" hidden>Clear learned ranking</button></div>
  <div class="panel"><h2>Blocked words</h2>
    <p>Giveaways with one of these words in the title are filtered out. Separate them with commas.</p>
    <textarea id="blocked" aria-label="Blocked words" placeholder="e.g. Kreuzfahrt, Lotto, Casino"></textarea>
    <div class="row"><button class="pb" id="saveblocked">Save blocked words</button></div></div>
  <div class="panel"><h2>Diagnostics</h2>
    <p>After a few days, export this and send it to whoever helps you tune the add-on. It contains what the detection found – no profile, no mail texts, no keys, and your name is masked.</p>
    <div class="row"><a class="pb" href="api/diagnostics" download="contest-assistant-diagnostics.json" data-testid="diag">Export diagnostics</a></div></div>
  <div class="panel"><h2>Stay safe</h2>
    <p>Use a separate email address just for giveaways. Its spam folder is checked too, because win mails often land there.</p>
    <p>Real prizes never cost money. Anyone asking for fees, shipping costs or bank details is running a scam.</p>
    <p>Leave partner marketing boxes unticked, otherwise your address gets passed on. Only give your phone number when it’s required.</p></div>`;
  loadFeeds();
  loadInterests();
  const h = $('#hahost'), pt = $('#haport');
  let saved = {}; try { saved = JSON.parse(localStorage.getItem('ca-script') || '{}'); } catch {}
  h.value = saved.host || (/^(\d+\.){3}\d+$|\.local$/.test(location.hostname) ? location.hostname : '');
  pt.value = saved.port || s.report_port;
  const scriptUrl = () => `api/userscript/${encodeURIComponent(h.value.trim())}/${encodeURIComponent(pt.value.trim())}/contest-assistant.user.js`;
  const sync = () => { $('#instscript').href = scriptUrl(); try { localStorage.setItem('ca-script', JSON.stringify({host:h.value.trim(), port:pt.value.trim()})); } catch {} };
  h.oninput = pt.oninput = sync; sync();
  $('#instscript').onclick = e => {
    if(!h.value.trim()){ e.preventDefault(); toast('Enter your Home Assistant address first'); return; }
    // The Home Assistant app can't run Tampermonkey and often ignores links to new tabs
    if(/Home ?Assistant\//i.test(navigator.userAgent)){
      e.preventDefault();
      $('#scripthelp').textContent = 'The Home Assistant app can’t install scripts. Open Home Assistant in Firefox with Tampermonkey (or on a computer) and tap Install script there.';
      return;
    }
    $('#scripthelp').textContent = 'Nothing happened? Tampermonkey isn’t installed in this browser, or it didn’t recognise the script. Tap Copy script, then in Tampermonkey: Create a new script, paste, save.';
  };
  $('#cpyscript').onclick = async () => {
    if(!h.value.trim()) return toast('Enter your Home Assistant address first');
    const r = await fetch(scriptUrl());
    const txt = await r.text();
    if(!r.ok){ try { toast(JSON.parse(txt).error); } catch { toast('Couldn’t build the script'); } return; }
    try { await navigator.clipboard.writeText(txt); toast('Script copied. In Tampermonkey: Create a new script, paste, save.'); }
    catch { toast('Copy failed, use Install script instead'); }
  };
  $('#resetkey').onclick = async () => {
    await api('userscript/reset-key', {method:'POST'});
    toast('New key created. Install the script again on every device.');
  };
  const bw = await api('blocked-words');
  $('#blocked').value = bw.from_ui.join(', ');
  if(bw.from_config.length) $('#blocked').placeholder = 'Also from Configuration: ' + bw.from_config.join(', ');
  $('#saveblocked').onclick = async () => {
    await api('blocked-words', {method:'POST', body:JSON.stringify({words: $('#blocked').value.split(',')})});
    toast('Blocked words saved');
  };
  $('#feedform').onsubmit = async e => {
    e.preventDefault();
    const url = $('#feedurl').value.trim(); $('#feedmsg').textContent = 'Checking the feed …'; $('#feedmsg').className = '';
    const r = await api('feeds', {method:'POST', body:JSON.stringify({url})});
    $('#feedmsg').textContent = r.ok ? `Added. ${r.message}` : r.message;
    $('#feedmsg').className = r.ok ? 'ok' : 'err';
    if(r.ok){ $('#feedurl').value = ''; loadFeeds(); }
  };
  $('#imaptest').onclick = async () => {
    const m = $('#imapmsg'); m.className = ''; m.textContent = 'Connecting …';
    const r = await api('imap/test');
    if(r.ok){ m.className = 'ok'; m.textContent = `Connected. Checking: ${r.checked.join(', ')}.` + (r.spam.length ? '' : ' No spam folder found, add it under imap_folders.'); }
    else { m.className = 'err'; m.textContent = r.error; }
  };
  $('#bm').onclick = e => { e.preventDefault(); toast('Don’t tap it here. Drag the button to your bookmarks bar.'); };
  $('#cpy').onclick = async () => { try { await navigator.clipboard.writeText(href); toast('Code copied'); } catch { prompt('Copy the code:', href); } };
}

async function loadInterests(){
  const list = $('#cats');
  const r = await api('interests');
  if(!list?.isConnected || tab !== 'setup') return;
  let likes = new Set(r.likes), dislikes = new Set(r.dislikes);
  const draw = () => {
    $('#cats').innerHTML = r.categories.map(c => {
      const st = likes.has(c.key) ? 'like' : dislikes.has(c.key) ? 'dislike' : '';
      const label = st === 'like' ? `✓ ${c.label}` : st === 'dislike' ? `✕ ${c.label}` : c.label;
      return `<button class="cat ${st}" data-cat="${c.key}" aria-pressed="${st === 'like'}">${esc(label)}</button>`;
    }).join('');
  };
  draw();
  const reset = $('#resetfeedback');
  reset.hidden = !r.learned_count;
  reset.onclick = async () => {
    await api('interests/feedback', {method:'DELETE'});
    reset.hidden = true;
    toast('Learned ranking cleared');
  };
  $('#cats').onclick = async e => {
    const b = e.target.closest('[data-cat]'); if(!b) return;
    const k = b.dataset.cat;
    if(likes.has(k)){ likes.delete(k); dislikes.add(k); }
    else if(dislikes.has(k)){ dislikes.delete(k); }
    else likes.add(k);
    draw();
    await api('interests', {method:'POST', body:JSON.stringify({likes:[...likes], dislikes:[...dislikes]})});
    stats();
  };
}

async function showStats(version=renderVersion){
  const s = await api('stats');
  if(tab !== 'stats' || version !== renderVersion) return;
  const max = Math.max(1, ...s.months.map(m => m.entries));
  const MF = new Intl.DateTimeFormat('en-GB', {month:'short'});
  $('#main').innerHTML = `
    <div class="summary small"><div class="stat"><span class="v">${s.entered}</span><span class="l">Entries</span></div>
      <div class="stat"><span class="v ${s.won ? 'win' : ''}">${s.won}</span><span class="l">Wins</span></div>
      <div class="stat"><span class="v">${s.win_rate}%</span><span class="l">Win rate</span></div></div>
    <div class="panel"><h2>Entries per month</h2>
      <div class="bars" role="img" aria-label="Entries per month">${s.months.map(m => `<div class="bar"><span class="bn">${m.entries}</span>
        <span class="bf" style="height:${Math.round(m.entries / max * 100)}%"></span><span class="bl">${MF.format(new Date(m.month + '-15'))}</span></div>`).join('')}</div></div>
    <div class="panel"><h2>Prizes</h2>
      <p>${plural(s.won,'win','wins')}, ${s.received} received, worth <b>${fmtEuro(s.value)}</b> in total.</p></div>
    <div class="panel"><h2>Your data</h2>
      <p>Data deletion requested at ${plural(s.deletions,'organizer','organizers')}. Unsubscribed from ${plural(s.unsubscribed,'newsletter','newsletters')}.</p></div>`;
}

function sourceMetrics(m){
  if(!m) return '<small class="src metrics">Waiting for the first scan</small>';
  if(m.error) return `<small class="src metrics">Last scan failed · ${esc(m.error)} · ${fmtTs(m.scan_at)}</small>`;
  return `<small class="src metrics">Last 30 days · ${m.checked} checked · ${m.suitable} suitable · ${m.discovered} first found here</small>`;
}

async function loadBuiltin(){
  const list = $('#builtin');
  const r = await api('sources');
  if(!list?.isConnected || tab !== 'setup') return;
  $('#builtin').innerHTML = r.builtin.map(s => `<li><span><b>${esc(s.label)}</b><br><small class="src">${esc(s.note)}${s.season ? ' · searched in November and December only' : ''}</small>${sourceMetrics(s.metrics)}</span>
    <label class="tick"><input type="checkbox" data-src="${esc(s.key)}" ${s.on && r.builtin_enabled ? 'checked' : ''} ${r.builtin_enabled ? '' : 'disabled'}> On</label></li>`).join('')
    + (r.builtin_enabled ? '' : '<li><span>Built-in sources are switched off in the Configuration tab (builtin_sources).</span></li>');
  $('#builtin').onchange = async e => {
    const c = e.target.closest('[data-src]'); if(!c) return;
    await api('sources/' + c.dataset.src, {method:'POST', body:JSON.stringify({on: c.checked})});
    toast(c.checked ? 'Source switched on' : 'Source switched off');
  };
}

async function loadFeeds(){
  const list = $('#feedlist');
  loadBuiltin();
  const f = await api('feeds');
  if(!list?.isConnected || tab !== 'setup') return;
  const rows = f.from_config.map(u => `<li><span>${esc(u)}${sourceMetrics(f.metrics[u])}</span><span class="src">from Configuration</span></li>`)
    .concat(f.from_ui.map(u => `<li><span>${esc(u)}${sourceMetrics(f.metrics[u])}</span><button class="linkbtn" data-delfeed="${esc(u)}">Remove</button></li>`));
  $('#feedlist').innerHTML = rows.join('') || '<li><span>No sources of your own yet.</span></li>';
}

// --- "Did you enter?" when you come back from a giveaway ------------------------
function remember(id, title){ try { sessionStorage.setItem('ca-pending', JSON.stringify({id, title, at: Date.now()})); } catch {} }
async function askIfEntered(){
  if(document.visibilityState !== 'visible') return;
  let p; try { p = JSON.parse(sessionStorage.getItem('ca-pending') || 'null'); } catch {}
  if(!p || Date.now() - p.at < 8000) return;
  sessionStorage.removeItem('ca-pending');
  const g = await api('giveaways/' + p.id);
  const dailyDue = g && g.status === 'entered' && g.daily && !isEnded(g) && !doneToday(g);
  if(!g || (g.status !== 'new' && !dailyDue)) {        // script or mail already marked it
    render(); stats();
    if(g && g.daily && doneToday(g)) round();            // today's round only goes on after a daily entry
    return;
  }
  $('#askq').textContent = dailyDue ? `Done for today with “${g.title}”?` : `Did you enter “${g.title}”?`;
  showAsk(true);
  $('#askyes').onclick = async () => {
    if(dailyDue) await api(`giveaways/${g.id}/entered-today`, {method:'POST'});
    else await api(`giveaways/${g.id}/status`, {method:'POST', body:JSON.stringify({status:'entered'})});
    toast(dailyDue ? 'Done for today' : 'Marked as entered'); render(); stats();
    if(dailyDue) return round(); else hideAsk();
  };
  $('#askno').onclick = hideAsk;
}
function doneToday(g){ return g.last_entry_at && new Date(g.last_entry_at*1000).toDateString() === new Date().toDateString(); }
function showAsk(question){
  $('#askyes').parentElement.hidden = !question; $('#asknext').hidden = question;
  $('#ask').style.display = 'block';
}
function hideAsk(){ $('#ask').style.display = 'none'; }
// Today's round: after a daily giveaway or advent door, offer the next one that's due today.
async function round(){
  const due = (await api('daily')) || [];
  if(!due.length){ return hideAsk(); }
  const next = due[0];
  $('#askq').textContent = `Next today (${due.length} left): “${next.title}”`;
  const link = $('#asknextlink');
  link.href = openHref(next);
  link.onclick = () => { remember(next.id, next.title); hideAsk(); };
  $('#askstop').onclick = hideAsk;
  showAsk(false);
}
document.addEventListener('visibilitychange', askIfEntered);
window.addEventListener('focus', askIfEntered);

async function unsub(domain){
  const r = await api(`senders/${encodeURIComponent(domain)}/unsubscribe`, {method:'POST'});
  if(r.done){ toast('Unsubscribed'); return showMails(); }
  if(!r.open){ toast('This sender has no unsubscribe link. Mark its mails as spam in GMX.'); return; }
  const safe = /^(https:\/\/|mailto:)/i.test(r.open) ? r.open : null;
  if(!safe) return toast('Unsupported unsubscribe link');
  if(!r.verified && !confirm('The unsubscribe link could not be verified. Open it anyway?')) return;
  window.open(safe, '_blank', 'noopener,noreferrer');
  toast('Finish on the page that opened, then mark the sender as unsubscribed.');
}

$('#main').addEventListener('submit', async e => {
  const f = e.target.closest('form[data-prize]'); if(!f) return;
  e.preventDefault();
  const r = await api(`giveaways/${f.dataset.prize}/prize`, {method:'POST', body:JSON.stringify({
    prize: f.prize.value, value: f.value.value, received: f.received.checked})});
  toast(r.error || 'Saved'); render();
});

async function runNow(job){
  await api('run/' + job, {method:'POST'});
  toast({search:'Searching, this takes a few minutes', recheck:'Checking end dates', mail:'Checking your inbox'}[job]);
  setTimeout(() => { render(); stats(); }, job === 'mail' ? 6000 : 15000);
}

function render(){
  const version = ++renderVersion;
  if(tab === 'mails') return showMails(version);
  if(tab === 'stats') return showStats(version);
  if(tab === 'setup') return showSetup(version);
  return showGiveaways(tab, version);
}

$('#nav').onclick = e => {
  const b = e.target.closest('button'); if(!b) return;
  document.querySelectorAll('#nav button').forEach(x => x.setAttribute('aria-selected', x === b));
  tab = b.dataset.t; render();
};
$('#main').addEventListener('click', async e => {
  const so = e.target.closest('[data-sort]');
  if(so){ SORT = so.dataset.sort; try { localStorage.setItem('ca-sort', SORT); } catch {} return render(); }
  const o = e.target.closest('[data-open]');
  if(o){ remember(+o.dataset.open, o.dataset.title); return; }
  const c = e.target.closest('[data-copy]');
  if(c){ try { await navigator.clipboard.writeText(c.dataset.copy); c.classList.add('done'); toast('Copied: ' + c.dataset.copy); } catch { prompt('Copy:', c.dataset.copy); } return; }
  const u = e.target.closest('[data-unsub]');
  if(u) return unsub(u.dataset.unsub);
  const done = e.target.closest('[data-unsub-done]');
  if(done){
    const r = await api(`senders/${encodeURIComponent(done.dataset.unsubDone)}/status`,
      {method:'POST', body:JSON.stringify({status:'unsubscribed'})});
    if(r.ok){ toast('Unsubscribed'); return showMails(); }
    return toast('Could not update the newsletter');
  }
  const d = e.target.closest('[data-delfeed]');
  if(d){ await api('feeds', {method:'DELETE', body:JSON.stringify({url:d.dataset.delfeed})}); toast('Feed removed'); return loadFeeds(); }
  const a = e.target.closest('[data-act]'); if(a) return act(a);
  const r = e.target.closest('[data-run]'); if(r) return runNow(r.dataset.run);
});
stats(); render();
